"""Валидация Workflow-графа: Errors / Warnings / Recommendations (Stage 3).

Один контракт для Simple / Visual / Developer Mode — одна модель nodes/edges.
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import Any, Optional

# Типы, которые считаются триггерами
TRIGGER_TYPES = {
    "manual", "telegram_trigger", "webhook", "schedule", "email_trigger",
    "app_event", "database_trigger", "file_trigger", "event_trigger",
}

# Управляющие узлы
CONTROL_TYPES = {
    "condition", "router", "switch", "keyword_switch",
    "loop", "iterator", "merge", "join", "filter",
    "delay", "wait", "approval", "subworkflow",
}

KNOWN_NODE_TYPES = TRIGGER_TYPES | CONTROL_TYPES | {
    "http", "print", "set", "text_input", "text_transform", "text_assemble",
    "llm", "agent", "email_send", "telegram_send",
    "google_sheets_append", "google_calendar_create_event",
    "code", "function", "error_handler", "logger", "notification", "checkpoint",
}


class Issue:
    __slots__ = ("level", "code", "message", "node_id", "edge_id", "path")

    def __init__(
        self,
        level: str,
        code: str,
        message: str,
        *,
        node_id: Optional[str] = None,
        edge_id: Optional[str] = None,
        path: Optional[str] = None,
    ):
        self.level = level  # error | warning | recommendation
        self.code = code
        self.message = message
        self.node_id = node_id
        self.edge_id = edge_id
        self.path = path

    def to_dict(self) -> dict:
        d = {"level": self.level, "code": self.code, "message": self.message}
        if self.node_id:
            d["node_id"] = self.node_id
        if self.edge_id:
            d["edge_id"] = self.edge_id
        if self.path:
            d["path"] = self.path
        return d


def validate_workflow_graph(
    nodes: list,
    edges: list,
    *,
    connections_available: Optional[set[int | str]] = None,
    max_nodes: int = 200,
    require_trigger: bool = True,
) -> dict:
    """
    Возвращает:
    {
      "valid": bool,          # нет errors
      "errors": [...],
      "warnings": [...],
      "recommendations": [...],
      "summary": {...}
    }
    """
    issues: list[Issue] = []
    nodes = nodes or []
    edges = edges or []

    if len(nodes) > max_nodes:
        issues.append(Issue("error", "too_many_nodes", f"Слишком много узлов: {len(nodes)} (макс. {max_nodes})"))

    id_set: set[str] = set()
    by_id: dict[str, dict] = {}
    for n in nodes:
        if not isinstance(n, dict):
            issues.append(Issue("error", "invalid_node", "Узел должен быть объектом"))
            continue
        nid = str(n.get("id") or "")
        if not nid:
            issues.append(Issue("error", "missing_node_id", "У узла нет id"))
            continue
        if nid in id_set:
            issues.append(Issue("error", "duplicate_node_id", f"Дублирующий id узла: {nid}", node_id=nid))
        id_set.add(nid)
        by_id[nid] = n
        ntype = n.get("type") or ""
        if ntype and ntype not in KNOWN_NODE_TYPES:
            issues.append(Issue(
                "warning", "unknown_node_type",
                f"Неизвестный тип узла «{ntype}» — может не исполняться",
                node_id=nid,
            ))
        if ntype in ("http", "email_send", "telegram_send") and not (n.get("config") or {}):
            issues.append(Issue("warning", "empty_config", "Пустая конфигурация узла", node_id=nid))

    # Edges
    out_edges: dict[str, list] = defaultdict(list)
    in_degree: dict[str, int] = {nid: 0 for nid in id_set}
    for e in edges:
        if not isinstance(e, dict):
            issues.append(Issue("error", "invalid_edge", "Связь должна быть объектом"))
            continue
        eid = str(e.get("id") or f"{e.get('from_node')}-{e.get('to_node')}")
        src = str(e.get("from_node") or e.get("source") or "")
        dst = str(e.get("to_node") or e.get("target") or "")
        if src not in id_set:
            issues.append(Issue("error", "edge_bad_source", f"Связь ссылается на неизвестный узел {src}", edge_id=eid))
            continue
        if dst not in id_set:
            issues.append(Issue("error", "edge_bad_target", f"Связь ссылается на неизвестный узел {dst}", edge_id=eid))
            continue
        if e.get("type") == "tool":
            continue  # agent tool edges — отдельная семантика
        out_edges[src].append(e)
        in_degree[dst] = in_degree.get(dst, 0) + 1

    triggers = [n for n in nodes if isinstance(n, dict) and (n.get("type") in TRIGGER_TYPES)]
    if require_trigger and not triggers:
        issues.append(Issue("error", "no_trigger", "В Workflow нет триггера (manual / webhook / schedule / …)"))
    if len(triggers) > 1:
        issues.append(Issue(
            "warning", "multiple_triggers",
            f"Несколько триггеров ({len(triggers)}) — при запуске используется один источник события",
        ))

    # Неподдерживаемые циклы: циклы без loop/iterator
    loop_nodes = {str(n["id"]) for n in nodes if isinstance(n, dict) and n.get("type") in ("loop", "iterator")}
    cycle_nodes = _find_cycles(id_set, out_edges)
    bad_cycle = [c for c in cycle_nodes if c not in loop_nodes]
    if bad_cycle:
        issues.append(Issue(
            "error", "unsupported_cycle",
            "Обнаружен цикл без узла Loop/Iterator: " + ", ".join(sorted(bad_cycle)[:8]),
            path="control_flow",
        ))

    # Condition/Router: исходящие рёбра с condition
    for n in nodes:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or "")
        ntype = n.get("type")
        outs = out_edges.get(nid, [])
        if ntype in ("condition",):
            labels = {(e.get("condition") or "").lower() for e in outs}
            if outs and not (labels & {"true", "false"}):
                issues.append(Issue(
                    "warning", "condition_no_labels",
                    "У Condition нет исходящих рёбер с condition true/false",
                    node_id=nid,
                ))
        if ntype in ("switch", "router", "keyword_switch"):
            if not outs:
                issues.append(Issue("warning", "router_no_branches", "Router/Switch без исходящих ветвей", node_id=nid))
        if ntype in ("loop", "iterator"):
            cfg = n.get("config") or {}
            if not cfg.get("items") and not cfg.get("collection") and not cfg.get("count"):
                issues.append(Issue(
                    "warning", "loop_no_source",
                    "Loop/Iterator без источника items/collection/count",
                    node_id=nid,
                ))
            max_iter = cfg.get("max_iterations") or cfg.get("limit")
            if max_iter is None:
                issues.append(Issue(
                    "recommendation", "loop_limit",
                    "Задайте max_iterations для Loop, чтобы избежать исчерпания ресурсов",
                    node_id=nid,
                ))
        if ntype == "subworkflow":
            cfg = n.get("config") or {}
            if not cfg.get("workflow_id") and not cfg.get("workflow_version_id"):
                issues.append(Issue("error", "subworkflow_missing_ref", "Subworkflow без ссылки на workflow", node_id=nid))

        # connection ref
        cfg = n.get("config") or {}
        conn = cfg.get("connection_id") or cfg.get("connection")
        if conn is not None and connections_available is not None:
            if str(conn) not in {str(c) for c in connections_available}:
                issues.append(Issue(
                    "error", "missing_connection",
                    f"Подключение {conn} не найдено или недоступно",
                    node_id=nid,
                ))

    # Dead ends / isolated
    if id_set:
        reachable = _reachable_from_triggers(triggers, out_edges, id_set)
        unreachable = id_set - reachable
        # исключаем tool-only
        for uid in sorted(unreachable):
            issues.append(Issue(
                "warning", "unreachable_node",
                f"Узел {uid} недостижим от триггера",
                node_id=uid,
            ))

    # Join without parallel branches — soft
    for n in nodes:
        if isinstance(n, dict) and n.get("type") in ("merge", "join"):
            nid = str(n["id"])
            if in_degree.get(nid, 0) < 2:
                issues.append(Issue(
                    "recommendation", "join_single_input",
                    "Merge/Join с одним входом — проверьте параллельные ветви",
                    node_id=nid,
                ))

    errors = [i.to_dict() for i in issues if i.level == "error"]
    warnings = [i.to_dict() for i in issues if i.level == "warning"]
    recommendations = [i.to_dict() for i in issues if i.level == "recommendation"]
    errors.extend(assert_code_nodes_allowed(nodes))
    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "recommendations": recommendations,
        "summary": {
            "nodes": len(nodes),
            "edges": len(edges),
            "triggers": len(triggers),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "recommendation_count": len(recommendations),
        },
    }


def _find_cycles(ids: set[str], out_edges: dict) -> set[str]:
    """Возвращает узлы, входящие в циклы (упрощённый DFS)."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {i: WHITE for i in ids}
    in_cycle: set[str] = set()

    def dfs(u: str, stack: list[str]):
        color[u] = GRAY
        stack.append(u)
        for e in out_edges.get(u, []):
            v = str(e.get("to_node") or e.get("target") or "")
            if v not in color:
                continue
            if color[v] == GRAY:
                # cycle
                try:
                    idx = stack.index(v)
                    in_cycle.update(stack[idx:])
                except ValueError:
                    in_cycle.add(v)
            elif color[v] == WHITE:
                dfs(v, stack)
        stack.pop()
        color[u] = BLACK

    for i in ids:
        if color[i] == WHITE:
            dfs(i, [])
    return in_cycle


def _reachable_from_triggers(triggers: list, out_edges: dict, ids: set[str]) -> set[str]:
    start = [str(t["id"]) for t in triggers if isinstance(t, dict) and t.get("id")]
    if not start and ids:
        # fallback: nodes with in-degree 0
        return ids  # не спамим unreachable если триггеров нет (уже error)
    seen: set[str] = set()
    q = deque(start)
    while q:
        u = q.popleft()
        if u in seen:
            continue
        seen.add(u)
        for e in out_edges.get(u, []):
            v = str(e.get("to_node") or e.get("target") or "")
            if v and v not in seen:
                q.append(v)
    return seen


def assert_code_nodes_allowed(nodes: list) -> list[dict]:
    """Errors if graph has code nodes but sandbox disabled (cloud)."""
    from ..config import settings
    if settings.code_sandbox_allowed:
        return []
    errs = []
    for n in nodes or []:
        if (n.get("type") if isinstance(n, dict) else getattr(n, "type", None)) in ("code", "function"):
            nid = n.get("id") if isinstance(n, dict) else getattr(n, "id", "?")
            errs.append({
                "level": "error",
                "code": "code_disabled",
                "node_id": nid,
                "message": "Code-узел отключён в этом окружении (cloud). Включите CODE_SANDBOX_ALLOW_IN_CLOUD или удалите узел.",
            })
    return errs
