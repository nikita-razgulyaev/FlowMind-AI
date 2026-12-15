"""Живое совместное редактирование рабочей копии сценария.

Как это работает:
- Каждый открытый сценарий — «комната» в памяти сервера с актуальным графом и номером ревизии.
- Клиенты шлют не весь граф, а мелкие операции (изменить поле шага, переместить карточку, добавить связь…).
  Сервер применяет их по очереди, поэтому порядок один для всех, и рассылает остальным.
- Конфликты решаются «последний записал — выиграл», но по отдельным полям: если один правит промпт шага, а другой двигает
  соседнюю карточку, оба изменения сохраняются.
- Сервер сам сохраняет рабочую копию в базу (через секунду после последней правки и при выходе последнего участника).
- Курсоры и выделение шагов — только пересылка между участниками, в базу не попадают.

Ограничения: комната живёт в одном процессе. При нескольких копиях сервера нужно направлять участников одного сценария
на одну копию (см. docs/OPERATIONS.md), иначе остальные получат отказ «комната на другом узле».
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
import zlib
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import HTTPException
from fastapi import WebSocket

from ..config import settings
from ..database import async_session
from ..models import User, Workflow, utcnow
from . import versioning
from .leader import LeaderLock

log = logging.getLogger("flowmind.collab")

MAX_EDGES = 2000
MAX_CONFIG_BYTES = 200_000
MAX_MESSAGE_BYTES = 1_000_000
SAVE_DEBOUNCE = 0.8          # секунд тишины перед автосохранением
SAVE_MAX_WAIT = 5.0          # но не дольше этого при непрерывной правке
RATE_WINDOW = 10.0
RATE_MAX_MESSAGES = 800      # сообщений от одного участника за окно (курсор шлётся часто)
PALETTE = ["#ef4444", "#f59e0b", "#10b981", "#3b82f6", "#8b5cf6", "#ec4899", "#14b8a6", "#f97316"]

CLOSE_RELOAD, CLOSE_FORBIDDEN, CLOSE_ELSEWHERE, CLOSE_RATE = 4001, 4003, 4009, 4429


class OpError(ValueError):
    """Операция составлена неверно (в отличие от операции над уже удалённым шагом, которая просто игнорируется)."""


# ---------------------------------------------------------------- модель графа и операции

def _num(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 1e7:
        raise OpError("координаты должны быть числами")
    return round(float(v), 1)


def _position(p: Any) -> Optional[dict]:
    if p is None:
        return None
    if not isinstance(p, dict) or "x" not in p or "y" not in p:
        raise OpError("position должен быть {x, y}")
    return {"x": _num(p["x"]), "y": _num(p["y"])}


def _ident(v: Any, what: str, limit: int = 100) -> str:
    if not isinstance(v, str) or not v or len(v) > limit:
        raise OpError(f"{what}: нужна непустая строка до {limit} символов")
    return v


def _json_size(value: Any) -> int:
    try:
        return len(json.dumps(value, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        raise OpError("значение нельзя сохранить как JSON")


def normalize_node(raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise OpError("шаг должен быть объектом")
    node = {"id": _ident(raw.get("id"), "id шага"), "type": _ident(raw.get("type"), "тип шага", 60)}
    config = raw.get("config") or {}
    if not isinstance(config, dict):
        raise OpError("config должен быть объектом")
    if _json_size(config) > MAX_CONFIG_BYTES:
        raise OpError("настройки шага слишком большие")
    node["config"] = config
    pos = _position(raw.get("position"))
    if pos:
        node["position"] = pos
    return node


def normalize_edge(raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise OpError("связь должна быть объектом")
    edge = {
        "id": _ident(raw.get("id"), "id связи"),
        "from_node": _ident(raw.get("from_node"), "from_node"),
        "to_node": _ident(raw.get("to_node"), "to_node"),
        "type": raw.get("type") if isinstance(raw.get("type"), str) and raw.get("type") else "next",
    }
    cond = raw.get("condition")
    if cond not in (None, ""):
        if not isinstance(cond, str) or len(cond) > 200:
            raise OpError("condition должен быть строкой")
        edge["condition"] = cond
    return edge


@dataclass
class GraphState:
    name: str = ""
    description: str = ""
    nodes: dict[str, dict] = field(default_factory=dict)
    edges: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def from_lists(cls, name: str, description: str, nodes: list, edges: list) -> "GraphState":
        st = cls(name=name or "", description=description or "")
        for n in nodes or []:
            try:
                node = normalize_node(n)
                st.nodes[node["id"]] = node
            except OpError:
                continue                      # повреждённый шаг из старых данных не должен блокировать комнату
        for e in edges or []:
            try:
                edge = normalize_edge(e)
            except OpError:
                continue
            if edge["from_node"] in st.nodes and edge["to_node"] in st.nodes:
                st.edges[edge["id"]] = edge
        return st

    def to_dict(self) -> dict:
        return {"name": self.name, "description": self.description, "nodes": list(self.nodes.values()), "edges": list(self.edges.values())}


def apply_op(state: GraphState, op: Any, *, max_nodes: Optional[int] = None) -> Optional[dict]:
    """Применяет операцию. Возвращает нормализованную операцию для рассылки, None — если менять нечего
    (например, шаг уже удалён другим участником), и бросает OpError, если операция составлена неверно."""
    if not isinstance(op, dict):
        raise OpError("операция должна быть объектом")
    kind = op.get("t")
    limit = max_nodes if max_nodes is not None else settings.max_nodes_per_workflow

    if kind == "meta":
        out: dict[str, Any] = {"t": "meta"}
        if "name" in op:
            if not isinstance(op["name"], str) or len(op["name"]) > 200:
                raise OpError("название: строка до 200 символов")
            state.name = out["name"] = op["name"]
        if "description" in op:
            if not isinstance(op["description"], str) or len(op["description"]) > 1000:
                raise OpError("описание: строка до 1000 символов")
            state.description = out["description"] = op["description"]
        return out if len(out) > 1 else None

    if kind == "node.add":
        node = normalize_node(op.get("node"))
        if node["id"] not in state.nodes and len(state.nodes) >= limit:
            raise OpError(f"Максимум {limit} шагов в сценарии")
        state.nodes[node["id"]] = node
        return {"t": "node.add", "node": node}

    if kind == "node.remove":
        nid = _ident(op.get("id"), "id шага")
        if nid not in state.nodes:
            return None
        del state.nodes[nid]
        for eid in [k for k, e in state.edges.items() if e["from_node"] == nid or e["to_node"] == nid]:
            del state.edges[eid]
        return {"t": "node.remove", "id": nid}

    if kind == "node.config":
        nid = _ident(op.get("id"), "id шага")
        node = state.nodes.get(nid)
        sets, unsets = op.get("set"), op.get("unset")
        sets = {} if sets is None else sets
        unsets = [] if unsets is None else unsets
        if not isinstance(sets, dict) or not isinstance(unsets, list):
            raise OpError("set — объект, unset — список")
        for key in list(sets) + list(unsets):
            _ident(key, "ключ настройки", 100)
        if node is None:
            return None
        config = dict(node["config"])
        config.update(sets)
        for key in unsets:
            config.pop(key, None)
        if _json_size(config) > MAX_CONFIG_BYTES:
            raise OpError("настройки шага слишком большие")
        node["config"] = config
        return {"t": "node.config", "id": nid, "set": sets, "unset": [k for k in unsets if isinstance(k, str)]}

    if kind == "node.move":
        nid = _ident(op.get("id"), "id шага")
        pos = _position(op.get("position"))
        if pos is None:
            raise OpError("position обязателен")
        node = state.nodes.get(nid)
        if node is None:
            return None
        node["position"] = pos
        return {"t": "node.move", "id": nid, "position": pos}

    if kind == "edge.add":
        edge = normalize_edge(op.get("edge"))
        if edge["from_node"] not in state.nodes or edge["to_node"] not in state.nodes:
            return None                       # один из шагов удалён другим участником
        if edge["id"] not in state.edges and len(state.edges) >= MAX_EDGES:
            raise OpError("Слишком много связей")
        state.edges[edge["id"]] = edge
        return {"t": "edge.add", "edge": edge}

    if kind == "edge.remove":
        eid = _ident(op.get("id"), "id связи")
        if eid not in state.edges:
            return None
        del state.edges[eid]
        return {"t": "edge.remove", "id": eid}

    raise OpError(f"неизвестная операция: {kind!r}")


# ---------------------------------------------------------------- участники и комнаты

def color_for(user_id: int, taken: set[str]) -> str:
    start = zlib.crc32(str(user_id).encode()) % len(PALETTE)
    for i in range(len(PALETTE)):
        c = PALETTE[(start + i) % len(PALETTE)]
        if c not in taken:
            return c
    return PALETTE[start]


@dataclass(eq=False)
class Peer:
    id: str
    user_id: int
    name: str
    color: str
    ws: WebSocket
    queue: "asyncio.Queue[Optional[str]]" = field(default_factory=lambda: asyncio.Queue(maxsize=500))
    writer: Optional[asyncio.Task] = None
    selection: Optional[str] = None
    hits: list = field(default_factory=list)
    closed: bool = False

    def public(self) -> dict:
        return {"id": self.id, "user_id": self.user_id, "name": self.name, "color": self.color, "selection": self.selection}


@dataclass(eq=False)
class Room:
    workflow_id: int
    draft_id: str
    state: GraphState
    owner_id: int
    rev: int = 0
    saved_rev: int = 0
    peers: dict[str, Peer] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    save_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    save_task: Optional[asyncio.Task] = None
    first_dirty: float = 0.0
    last_change: float = 0.0
    leader: Optional[LeaderLock] = None
    last_error: Optional[str] = None
    closed: bool = False

    @property
    def dirty(self) -> bool:
        return self.rev > self.saved_rev


def _dumps(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)


class Hub:
    def __init__(self) -> None:
        self.rooms: dict[int, Room] = {}
        self._create_lock = asyncio.Lock()

    # ----- отправка -----
    async def _writer(self, peer: Peer) -> None:
        try:
            while True:
                data = await peer.queue.get()
                if data is None:
                    return
                await peer.ws.send_text(data)
        except Exception:
            peer.closed = True

    def send(self, peer: Peer, payload: dict) -> None:
        if peer.closed:
            return
        try:
            peer.queue.put_nowait(_dumps(payload))
        except asyncio.QueueFull:
            peer.closed = True                  # участник не успевает читать: пусть переподключится и получит свежий снимок
            asyncio.ensure_future(self._close_peer(peer, 1013))

    def broadcast(self, room: Room, payload: dict, *, skip: Optional[Peer] = None) -> None:
        for p in list(room.peers.values()):
            if p is not skip:
                self.send(p, payload)

    async def _close_peer(self, peer: Peer, code: int) -> None:
        peer.closed = True
        try:
            await peer.ws.close(code=code)
        except Exception:
            pass

    # ----- комната -----
    async def _load(self, workflow_id: int) -> tuple[Workflow, GraphState, str]:
        async with async_session() as db:
            wf = await db.get(Workflow, workflow_id)
            if wf is None:
                raise HTTPException(404, "Workflow not found")
            draft = await versioning.current_draft(db, wf)
            await db.commit()
            return wf, GraphState.from_lists(draft.name or wf.name, draft.description or "", draft.nodes or [], draft.edges or []), draft.id

    async def _room_for(self, workflow_id: int) -> Optional[Room]:
        """Комната сценария; None, если она ведётся другим экземпляром сервера."""
        async with self._create_lock:
            room = self.rooms.get(workflow_id)
            wf, state, draft_id = await self._load(workflow_id)
            if room and room.draft_id != draft_id and not room.closed:
                # рабочую копию подменили (переход к версии, другая ветка): участники должны загрузить её заново
                await self._reload_room(room, "draft_changed")
                room = None
            if room and not room.closed:
                return room
            leader = LeaderLock(key=8_000_000 + workflow_id)
            if not await leader.acquire():
                return None
            room = Room(workflow_id=workflow_id, draft_id=draft_id, state=state, owner_id=wf.user_id, leader=leader)
            self.rooms[workflow_id] = room
            return room

    async def join(self, ws: WebSocket, workflow_id: int, user: User) -> Optional[tuple[Room, Peer]]:
        room = await self._room_for(workflow_id)
        if room is None:
            return None
        async with room.lock:
            taken = {p.color for p in room.peers.values()}
            peer = Peer(id=secrets.token_hex(6), user_id=user.id,
                        name=(user.name or "").strip() or user.email.split("@")[0], color=color_for(user.id, taken), ws=ws)
            peer.writer = asyncio.ensure_future(self._writer(peer))
            self.send(peer, {
                "type": "ready", "peer_id": peer.id, "color": peer.color, "rev": room.rev, "saved_rev": room.saved_rev,
                "state": room.state.to_dict(), "peers": [p.public() for p in room.peers.values()],
            })
            self.broadcast(room, {"type": "peer.join", "peer": peer.public()})
            room.peers[peer.id] = peer
        return room, peer

    async def leave(self, room: Room, peer: Peer) -> None:
        async with room.lock:
            room.peers.pop(peer.id, None)
            peer.closed = True
            peer.queue.put_nowait(None) if not peer.queue.full() else None
            self.broadcast(room, {"type": "peer.leave", "id": peer.id})
            empty = not room.peers
        if empty:
            await self._close_room(room)

    async def _close_room(self, room: Room) -> None:
        if room.dirty:
            await self.persist(room)
        async with self._create_lock:
            if room.peers or room.closed:
                return
            room.closed = True
            if self.rooms.get(room.workflow_id) is room:
                del self.rooms[room.workflow_id]
        if room.save_task:
            room.save_task.cancel()
        if room.leader:
            await room.leader.release()

    async def _reload_room(self, room: Room, reason: str) -> None:
        room.closed = True
        if self.rooms.get(room.workflow_id) is room:
            del self.rooms[room.workflow_id]
        for p in list(room.peers.values()):
            self.send(p, {"type": "reload", "reason": reason})
            asyncio.ensure_future(self._close_after_flush(p))
        room.peers.clear()
        if room.save_task:
            room.save_task.cancel()
        if room.leader:
            await room.leader.release()

    async def _close_after_flush(self, peer: Peer) -> None:
        for _ in range(20):                    # даём сообщению «reload» уйти из очереди
            if peer.queue.empty():
                break
            await asyncio.sleep(0.05)
        await self._close_peer(peer, CLOSE_RELOAD)

    # ----- внешние события (из HTTP-ручек) -----
    async def invalidate(self, workflow_id: int, reason: str = "changed") -> None:
        """Рабочая копия в базе заменена (версия, ветка, откат): участники перезагружают сценарий."""
        room = self.rooms.get(workflow_id)
        if room:
            await self._reload_room(room, reason)

    async def replace_state(self, workflow_id: int, name: str, description: str, nodes: list, edges: list) -> None:
        """Кто-то сохранил сценарий обычным запросом, минуя комнату: приводим комнату в соответствие и обновляем участников."""
        room = self.rooms.get(workflow_id)
        if not room or room.closed:
            return
        async with room.lock:
            room.state = GraphState.from_lists(name, description, nodes, edges)
            room.rev += 1
            room.saved_rev = room.rev
            self.broadcast(room, {"type": "snapshot", "reason": "saved_elsewhere", "rev": room.rev, "saved_rev": room.saved_rev, "state": room.state.to_dict()})

    # ----- сообщения участников -----
    def _rate_ok(self, peer: Peer) -> bool:
        now = time.monotonic()
        peer.hits = [t for t in peer.hits if now - t < RATE_WINDOW]
        peer.hits.append(now)
        return len(peer.hits) <= RATE_MAX_MESSAGES

    async def handle(self, room: Room, peer: Peer, msg: Any) -> bool:
        """Обрабатывает сообщение. False — соединение нужно закрыть."""
        if not self._rate_ok(peer):
            await self._close_peer(peer, CLOSE_RATE)
            return False
        if not isinstance(msg, dict):
            return True
        kind = msg.get("type")
        if kind == "ops":
            await self._apply_ops(room, peer, msg.get("ops"))
        elif kind == "cursor":
            try:
                x, y = _num(msg.get("x")), _num(msg.get("y"))
            except OpError:
                return True
            self.broadcast(room, {"type": "cursor", "id": peer.id, "x": x, "y": y}, skip=peer)
        elif kind == "select":
            sel = msg.get("id")
            peer.selection = sel if isinstance(sel, str) and 0 < len(sel) <= 100 else None
            self.broadcast(room, {"type": "select", "id": peer.id, "node": peer.selection}, skip=peer)
        elif kind == "flush":
            await self.persist(room)
        elif kind == "ping":
            self.send(peer, {"type": "pong"})
        return True

    async def _apply_ops(self, room: Room, peer: Peer, ops: Any) -> None:
        if not isinstance(ops, list) or len(ops) > 500:
            self.send(peer, {"type": "error", "code": "bad_ops", "message": "Неверный формат пакета операций"})
            self.send(peer, self._snapshot(room, "resync"))
            return
        owner_limit = None
        applied: list[dict] = []
        error: Optional[str] = None
        async with room.lock:
            for op in ops:
                try:
                    done = apply_op(room.state, op, max_nodes=owner_limit)
                except OpError as exc:
                    error = str(exc)
                    break
                if done:
                    applied.append(done)
            if applied:
                room.rev += 1
                self._touch(room)
                self.broadcast(room, {"type": "ops", "from": peer.id, "rev": room.rev, "ops": applied}, skip=peer)
            self.send(peer, {"type": "ack", "rev": room.rev})
            if error:
                self.send(peer, {"type": "error", "code": "bad_op", "message": error})
                self.send(peer, self._snapshot(room, "resync"))
        if applied:
            self._schedule_save(room)

    def _snapshot(self, room: Room, reason: str) -> dict:
        return {"type": "snapshot", "reason": reason, "rev": room.rev, "saved_rev": room.saved_rev, "state": room.state.to_dict()}

    # ----- сохранение -----
    def _touch(self, room: Room) -> None:
        now = time.monotonic()
        if not room.dirty or not room.first_dirty:
            room.first_dirty = now
        room.last_change = now

    def _schedule_save(self, room: Room) -> None:
        if room.save_task is None or room.save_task.done():
            room.save_task = asyncio.ensure_future(self._save_later(room))

    async def _save_later(self, room: Room) -> None:
        try:
            while room.dirty and not room.closed:
                now = time.monotonic()
                wait = min(room.last_change + SAVE_DEBOUNCE - now, room.first_dirty + SAVE_MAX_WAIT - now)
                if wait <= 0:
                    await self.persist(room)
                    if room.last_error:
                        return                  # не удалось сохранить: повторим при следующей правке или по кнопке
                    continue
                await asyncio.sleep(min(wait, 0.5))
        except asyncio.CancelledError:
            pass

    async def persist(self, room: Room) -> bool:
        async with room.save_lock:
            async with room.lock:
                rev = room.rev
                payload = room.state.to_dict()
            if rev == room.saved_rev and not room.last_error:
                self.broadcast(room, {"type": "saved", "rev": rev, "updated_at": None})
                return True
            try:
                updated_at = await self._write(room, payload)
            except HTTPException as exc:
                detail = exc.detail
                message = detail.get("message") if isinstance(detail, dict) else str(detail)
                return self._save_failed(room, message or "Не удалось сохранить сценарий")
            except Exception:
                log.exception("Сбой автосохранения сценария %s", room.workflow_id)
                return self._save_failed(room, "Не удалось сохранить сценарий, повторим при следующей правке")
            room.saved_rev = max(room.saved_rev, rev)
            room.last_error = None
            self.broadcast(room, {"type": "saved", "rev": rev, "updated_at": updated_at})
            return True

    def _save_failed(self, room: Room, message: str) -> bool:
        room.last_error = message
        self.broadcast(room, {"type": "save_error", "message": message})
        return False

    async def _write(self, room: Room, payload: dict) -> Optional[str]:
        from ..routers.workflows import _check_transition, _validate_graph        # отложенный импорт: роутеры сами используют сервисы
        from ..schemas import WorkflowCreate
        from .limits import get_user_plan, workflow_flags

        data = WorkflowCreate(name=payload["name"], description=payload["description"], nodes=payload["nodes"], edges=payload["edges"])
        _validate_graph(data)
        async with async_session() as db:
            wf = await db.get(Workflow, room.workflow_id)
            if wf is None:
                raise HTTPException(404, "Workflow not found")
            draft = await versioning.current_draft(db, wf)
            if draft.id != room.draft_id:
                await self._reload_room(room, "draft_changed")
                raise HTTPException(409, detail={"code": "draft_changed", "message": "Рабочая копия была заменена, перезагрузите страницу"})
            nodes, edges = payload["nodes"], payload["edges"]
            is_ai, has_tg = workflow_flags(nodes)
            category_changed = is_ai != wf.is_ai
            tg_changed = has_tg and not wf.has_telegram_trigger
            if category_changed or tg_changed:
                owner = await db.get(User, wf.user_id)
                plan = await get_user_plan(db, owner)
                await _check_transition(db, owner, plan, wf, is_ai, category_changed, tg_changed)
            wf.name, wf.description, wf.nodes, wf.edges = payload["name"], payload["description"], nodes, edges
            wf.is_ai, wf.has_telegram_trigger = is_ai, has_tg
            draft.name, draft.description, draft.nodes, draft.edges = payload["name"], payload["description"], nodes, edges
            draft.definition = {"nodes": nodes, "edges": edges}
            draft.is_ai, draft.has_telegram_trigger = is_ai, has_tg
            from .execution_plane import compute_plan_hash
            draft.plan_hash = compute_plan_hash(nodes, edges)
            draft.updated_at = utcnow()
            await db.commit()
            await db.refresh(wf)
            stamp = wf.updated_at.isoformat() if wf.updated_at else None
            changed_tg = tg_changed
        if changed_tg:
            try:
                from . import telegram_service
                async with async_session() as db:
                    await telegram_service.sync_user_webhooks(db, wf.user_id)
            except Exception:
                log.warning("Не удалось обновить Telegram-вебхуки после автосохранения")
        return stamp


hub = Hub()
