"""Доступ к сценариям: публичные (находятся по id), закрытые со ссылкой-ключом, редакторы и запросы на редактирование.

Принцип как в Figma: по ссылке сценарий можно только смотреть и копировать себе, а чтобы править вместе с владельцем,
нужно запросить доступ — владелец одобряет или отклоняет. Id сценария не меняется никогда, меняется только ключ ссылки.
"""
from __future__ import annotations

import copy
from datetime import timedelta
import hashlib
import hmac
import re
import secrets
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import (
    User, Workflow, WorkflowAccessRequest, WorkflowBranch, WorkflowCollaborator, WorkflowVersion, utcnow,
)
from ..security import decrypt_value, encrypt_value
from ..services import access, notifications, versioning
from ..services.limits import check_workflow_quota, get_user_plan, workflow_flags
from ..services.ratelimit import client_ip, webhook_limiter
from ..services.versioning import MAIN

router = APIRouter()

_ID_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"          # без похожих символов (0/o, 1/l/i)
_SECRET_KEY = re.compile(r"(token|secret|password|passwd|api[_-]?key|authorization|connection|credential)", re.I)
Visibility = Literal["private", "link", "public"]
MAX_PENDING_REQUESTS = 50
MAX_REQUESTS_PER_HOUR = 10


# ---------------------------------------------------------------- вспомогательное

def new_public_id() -> str:
    return "".join(secrets.choice(_ID_ALPHABET) for _ in range(10))


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _new_key() -> str:
    return secrets.token_urlsafe(24)           # 192 бита


async def ensure_public_id(db: AsyncSession, wf: Workflow) -> str:
    if wf.public_id:
        return wf.public_id
    for _ in range(10):
        candidate = new_public_id()
        taken = (await db.execute(select(Workflow.id).where(Workflow.public_id == candidate))).first()
        if not taken:
            wf.public_id = candidate
            await db.flush()
            return candidate
    raise HTTPException(500, "Не удалось выдать идентификатор, повторите попытку")


def _key_ok(wf: Workflow, key: Optional[str]) -> bool:
    if not key or not wf.share_token_hash:
        return False
    return hmac.compare_digest(_hash_key(key), wf.share_token_hash)


def _display(user: Optional[User]) -> Optional[dict]:
    if user is None:
        return None
    return {"id": user.id, "name": (user.name or "").strip() or user.email.split("@")[0], "email": user.email}


def sanitize_nodes(nodes: list) -> list:
    """Для показа посторонним: убираем подключения и всё, что похоже на секреты. Структура и тексты остаются."""
    def clean(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {k: clean(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v, key) for v in value]
        if _SECRET_KEY.search(key or "") and value not in (None, "", False, 0):
            return ""
        return value

    return [clean(copy.deepcopy(n)) for n in nodes or []]


async def optional_user(request: Request, db: AsyncSession = Depends(get_db)) -> Optional[User]:
    try:
        return await get_current_user(request, db)
    except HTTPException:
        return None


async def _main_head(db: AsyncSession, wf: Workflow) -> Optional[WorkflowVersion]:
    await versioning.ensure_branches(db, wf)
    main = (
        await db.execute(select(WorkflowBranch).where(WorkflowBranch.workflow_id == wf.id, WorkflowBranch.name == MAIN))
    ).scalar_one_or_none()
    if main and main.head_version_id:
        return await db.get(WorkflowVersion, main.head_version_id)
    return None


async def _load_public(db: AsyncSession, request: Request, public_id: str, key: Optional[str], user: Optional[User]) -> tuple[Workflow, Optional[str]]:
    """Находит сценарий для просмотра. Не видно — всегда 404, чтобы нельзя было узнать, существует ли закрытый сценарий."""
    webhook_limiter.check(f"public:{client_ip(request)}", "Слишком много запросов, подождите минуту")
    wf = (await db.execute(select(Workflow).where(Workflow.public_id == public_id.lower()))).scalar_one_or_none()
    role = await access.role_for(db, user, wf) if (wf and user) else None
    if wf is None or not (wf.visibility == "public" or (wf.visibility == "link" and _key_ok(wf, key)) or role):
        raise HTTPException(404, detail={"code": "not_found", "message": "Сценарий не найден или доступ закрыт"})
    return wf, role


# ---------------------------------------------------------------- владелец: доступ

class SharingIn(BaseModel):
    visibility: Visibility


class CollaboratorIn(BaseModel):
    email: EmailStr
    role: Literal["editor", "viewer"] = "editor"


class RoleIn(BaseModel):
    role: Literal["editor", "viewer"]


class DecisionIn(BaseModel):
    role: Literal["editor", "viewer"] = "editor"


async def _sharing_dto(db: AsyncSession, wf: Workflow) -> dict:
    public_id = await ensure_public_id(db, wf)
    collabs = (
        await db.execute(
            select(WorkflowCollaborator, User).join(User, User.id == WorkflowCollaborator.user_id)
            .where(WorkflowCollaborator.workflow_id == wf.id).order_by(WorkflowCollaborator.created_at)
        )
    ).all()
    requests = (
        await db.execute(
            select(WorkflowAccessRequest, User).join(User, User.id == WorkflowAccessRequest.user_id)
            .where(WorkflowAccessRequest.workflow_id == wf.id, WorkflowAccessRequest.status == "pending")
            .order_by(WorkflowAccessRequest.created_at)
        )
    ).all()
    head = await _main_head(db, wf)
    key = decrypt_value(wf.share_token_enc) if wf.visibility == "link" and wf.share_token_enc else None
    return {
        "public_id": public_id,
        "visibility": wf.visibility,
        "path": f"/p/{public_id}" + (f"?key={key}" if key else ""),
        "has_key": bool(key),
        "shared_version": ({"id": head.id, "number": head.version_number, "message": head.message or ""} if head else None),
        "collaborators": [{"user_id": u.id, "name": _display(u)["name"], "email": u.email, "role": c.role} for c, u in collabs],
        "requests": [
            {"id": r.id, "user": _display(u), "message": r.message or "", "created_at": r.created_at.isoformat() if r.created_at else None}
            for r, u in requests
        ],
    }


@router.get("/workflows/{workflow_id}/sharing")
async def get_sharing(workflow_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf = await access.load_for_owner(db, user, workflow_id)
    dto = await _sharing_dto(db, wf)
    await db.commit()
    return dto


@router.put("/workflows/{workflow_id}/sharing")
async def set_sharing(workflow_id: int, data: SharingIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf = await access.load_for_owner(db, user, workflow_id)
    await ensure_public_id(db, wf)
    wf.visibility = data.visibility
    if data.visibility == "link":
        if not wf.share_token_hash:
            key = _new_key()
            wf.share_token_hash, wf.share_token_enc = _hash_key(key), encrypt_value(key)
    else:
        wf.share_token_hash = wf.share_token_enc = None      # закрыли или сделали публичным — старые ссылки перестают работать
    dto = await _sharing_dto(db, wf)
    await db.commit()
    return dto


@router.post("/workflows/{workflow_id}/sharing/rotate")
async def rotate_link(workflow_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Обновить ссылку: старый ключ перестаёт работать, id сценария остаётся прежним."""
    wf = await access.load_for_owner(db, user, workflow_id)
    if wf.visibility != "link":
        raise HTTPException(409, detail={"code": "not_link_mode", "message": "Ссылку можно обновить, только когда доступ открыт по ссылке"})
    key = _new_key()
    wf.share_token_hash, wf.share_token_enc = _hash_key(key), encrypt_value(key)
    dto = await _sharing_dto(db, wf)
    await db.commit()
    return dto


@router.post("/workflows/{workflow_id}/collaborators")
async def add_collaborator(workflow_id: int, data: CollaboratorIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf = await access.load_for_owner(db, user, workflow_id)
    target = (await db.execute(select(User).where(func.lower(User.email) == data.email.lower()))).scalar_one_or_none()
    if target is None:
        raise HTTPException(404, detail={"code": "user_not_found", "message": "Пользователь с такой почтой не найден"})
    if target.id == wf.user_id:
        raise HTTPException(409, detail={"code": "is_owner", "message": "Это владелец сценария"})
    row = (await db.execute(select(WorkflowCollaborator).where(WorkflowCollaborator.workflow_id == wf.id, WorkflowCollaborator.user_id == target.id))).scalar_one_or_none()
    if row:
        row.role = data.role
    else:
        db.add(WorkflowCollaborator(workflow_id=wf.id, user_id=target.id, role=data.role, added_by=user.id))
        await notifications.notify(
            db, target.id, notifications.ADDED_COLLABORATOR,
            f"{_display(user)['name']} добавил вас в сценарий «{wf.name}» ({'редактор' if data.role == 'editor' else 'зритель'})",
            link=f"/workflow/{wf.id}" if data.role == "editor" else f"/p/{await ensure_public_id(db, wf)}",
            data={"workflow_id": wf.id, "role": data.role},
        )
    await db.flush()
    dto = await _sharing_dto(db, wf)
    await db.commit()
    return dto


@router.put("/workflows/{workflow_id}/collaborators/{user_id}")
async def change_collaborator(workflow_id: int, user_id: int, data: RoleIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf = await access.load_for_owner(db, user, workflow_id)
    row = (await db.execute(select(WorkflowCollaborator).where(WorkflowCollaborator.workflow_id == wf.id, WorkflowCollaborator.user_id == user_id))).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "Участник не найден")
    row.role = data.role
    dto = await _sharing_dto(db, wf)
    await db.commit()
    return dto


@router.delete("/workflows/{workflow_id}/collaborators/{user_id}")
async def remove_collaborator(workflow_id: int, user_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf = await access.load_for_owner(db, user, workflow_id)
    row = (await db.execute(select(WorkflowCollaborator).where(WorkflowCollaborator.workflow_id == wf.id, WorkflowCollaborator.user_id == user_id))).scalar_one_or_none()
    if row:
        await db.delete(row)
        await db.flush()
    dto = await _sharing_dto(db, wf)
    await db.commit()
    return dto


async def _decide(db: AsyncSession, user: User, workflow_id: int, request_id: int, approve: bool, role: str) -> dict:
    wf = await access.load_for_owner(db, user, workflow_id)
    req = await db.get(WorkflowAccessRequest, request_id)
    if not req or req.workflow_id != wf.id or req.status != "pending":
        raise HTTPException(404, "Запрос не найден")
    req.status = "approved" if approve else "denied"
    req.decided_at, req.decided_by = utcnow(), user.id
    if approve:
        row = (await db.execute(select(WorkflowCollaborator).where(WorkflowCollaborator.workflow_id == wf.id, WorkflowCollaborator.user_id == req.user_id))).scalar_one_or_none()
        if row:
            row.role = role
        else:
            db.add(WorkflowCollaborator(workflow_id=wf.id, user_id=req.user_id, role=role, added_by=user.id))
    await notifications.mark_request_resolved(db, wf.user_id, wf.id, req.id)
    if approve:
        await notifications.notify(
            db, req.user_id, notifications.ACCESS_APPROVED,
            f"Вам разрешили {'редактировать' if role == 'editor' else 'просматривать'} сценарий «{wf.name}»",
            link=f"/workflow/{wf.id}" if role == "editor" else f"/p/{wf.public_id}",
            data={"workflow_id": wf.id, "role": role},
        )
    else:
        await notifications.notify(
            db, req.user_id, notifications.ACCESS_DENIED, f"Владелец отклонил запрос доступа к сценарию «{wf.name}»",
            data={"workflow_id": wf.id},
        )
    await db.flush()
    dto = await _sharing_dto(db, wf)
    await db.commit()
    return dto


@router.post("/workflows/{workflow_id}/access-requests/{request_id}/approve")
async def approve_request(workflow_id: int, request_id: int, data: Optional[DecisionIn] = None, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _decide(db, user, workflow_id, request_id, True, (data or DecisionIn()).role)


@router.post("/workflows/{workflow_id}/access-requests/{request_id}/deny")
async def deny_request(workflow_id: int, request_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _decide(db, user, workflow_id, request_id, False, "viewer")


@router.get("/workflows/shared-with-me")
async def shared_with_me(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Чужие сценарии, где вам выдан доступ. Маршрут объявлен до /workflows/{id}, чтобы «shared-with-me» не принимали за номер."""
    rows = (
        await db.execute(
            select(Workflow, WorkflowCollaborator, User)
            .join(WorkflowCollaborator, WorkflowCollaborator.workflow_id == Workflow.id)
            .join(User, User.id == Workflow.user_id)
            .where(WorkflowCollaborator.user_id == user.id)
            .order_by(Workflow.updated_at.desc())
        )
    ).all()
    return [
        {"id": w.id, "name": w.name, "description": w.description or "", "role": c.role, "public_id": w.public_id,
         "owner": _display(o)["name"], "updated_at": w.updated_at.isoformat() if w.updated_at else None}
        for w, c, o in rows
    ]


# ---------------------------------------------------------------- просмотр по id или ссылке

class AccessRequestIn(BaseModel):
    message: str = Field(default="", max_length=500)


@router.get("/public/workflows/{public_id}")
async def view_public(public_id: str, request: Request, key: Optional[str] = None,
                      user: Optional[User] = Depends(optional_user), db: AsyncSession = Depends(get_db)):
    wf, role = await _load_public(db, request, public_id, key, user)
    head = await _main_head(db, wf)
    await db.commit()
    if head is None:
        raise HTTPException(404, detail={"code": "no_commits", "message": "Владелец ещё не зафиксировал ни одной версии"})
    request_status = None
    if user and not role:
        last = (
            await db.execute(
                select(WorkflowAccessRequest.status).where(WorkflowAccessRequest.workflow_id == wf.id, WorkflowAccessRequest.user_id == user.id)
                .order_by(WorkflowAccessRequest.created_at.desc()).limit(1)
            )
        ).scalar_one_or_none()
        request_status = last
    owner = await db.get(User, wf.user_id)
    return {
        "public_id": wf.public_id,
        "name": head.name or wf.name,
        "description": head.description or "",
        "visibility": wf.visibility,
        "owner": _display(owner)["name"] if wf.visibility == "public" or role else None,    # автора скрытой ссылки не раскрываем
        "forked_from": wf.forked_from,
        "version": {"id": head.id, "number": head.version_number, "message": head.message or "",
                    "created_at": head.created_at.isoformat() if head.created_at else None},
        "nodes": sanitize_nodes(head.nodes or []) if role not in (access.OWNER, access.EDITOR) else (head.nodes or []),
        "edges": head.edges or [],
        "my_role": role,
        "workflow_id": wf.id if role in (access.OWNER, access.EDITOR) else None,
        "request_status": request_status,
        "signed_in": bool(user),
    }


@router.post("/public/workflows/{public_id}/access-request")
async def request_access(public_id: str, request: Request, data: Optional[AccessRequestIn] = None, key: Optional[str] = None,
                         user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Просьба разрешить редактирование. Доступна тем, кто уже видит сценарий (публичный или по ссылке)."""
    wf, role = await _load_public(db, request, public_id, key, user)
    if role in (access.OWNER, access.EDITOR):
        raise HTTPException(409, detail={"code": "already_has_access", "message": "У вас уже есть доступ к редактированию"})
    pending = (
        await db.execute(select(WorkflowAccessRequest.id).where(
            WorkflowAccessRequest.workflow_id == wf.id, WorkflowAccessRequest.user_id == user.id, WorkflowAccessRequest.status == "pending"))
    ).first()
    if pending:
        raise HTTPException(409, detail={"code": "request_pending", "message": "Запрос уже отправлен, дождитесь решения владельца"})
    # против спама: отклонённые запросы повторно подавать можно, но не чаще нескольких раз
    denied = (await db.execute(select(func.count()).select_from(WorkflowAccessRequest).where(
        WorkflowAccessRequest.workflow_id == wf.id, WorkflowAccessRequest.user_id == user.id, WorkflowAccessRequest.status == "denied"))).scalar() or 0
    if denied >= 3:
        raise HTTPException(429, detail={"code": "too_many_requests", "message": "Владелец несколько раз отклонил запрос"})
    # защита владельца от потока запросов: общее число ожидающих на сценарий и частота запросов с одного аккаунта
    waiting = (await db.execute(select(func.count()).select_from(WorkflowAccessRequest).where(
        WorkflowAccessRequest.workflow_id == wf.id, WorkflowAccessRequest.status == "pending"))).scalar() or 0
    if waiting >= MAX_PENDING_REQUESTS:
        raise HTTPException(429, detail={"code": "too_many_pending", "message": "У сценария слишком много неразобранных запросов, попробуйте позже"})
    hour_ago = utcnow() - timedelta(hours=1)
    recent = (await db.execute(select(func.count()).select_from(WorkflowAccessRequest).where(
        WorkflowAccessRequest.user_id == user.id, WorkflowAccessRequest.created_at > hour_ago))).scalar() or 0
    if recent >= MAX_REQUESTS_PER_HOUR:
        raise HTTPException(429, detail={"code": "slow_down", "message": "Слишком много запросов за час, подождите"})
    text = (data.message if data else "").strip()
    req = WorkflowAccessRequest(workflow_id=wf.id, user_id=user.id, message=text)
    db.add(req)
    await db.flush()
    who = _display(user)["name"]
    note = await notifications.notify(
        db, wf.user_id, notifications.ACCESS_REQUEST, f"{who} просит доступ к редактированию сценария «{wf.name}»",
        body=(f"«{text}»" if text else f"Почта: {user.email}"), link=f"/workflow/{wf.id}?share=1",
        data={"workflow_id": wf.id, "request_id": req.id, "user_id": user.id},
    )
    await db.commit()
    owner = await db.get(User, wf.user_id)
    if owner:
        await notifications.email_about_request(db, owner, note)
    return {"ok": True, "status": "pending"}


@router.post("/public/workflows/{public_id}/fork")
async def fork_public(public_id: str, request: Request, key: Optional[str] = None,
                      user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Копия сценария в вашем аккаунте: закрытая, без подключений и секретов, с историей с чистого листа."""
    wf, _role = await _load_public(db, request, public_id, key, user)
    head = await _main_head(db, wf)
    if head is None:
        raise HTTPException(404, detail={"code": "no_commits", "message": "Владелец ещё не зафиксировал ни одной версии"})
    nodes = sanitize_nodes(head.nodes or [])
    edges = copy.deepcopy(head.edges or [])
    is_ai, has_tg = workflow_flags(nodes)
    plan = await get_user_plan(db, user)
    await check_workflow_quota(db, user, plan, is_ai=is_ai, has_tg=has_tg, active=False)
    from ..services.hierarchy import ensure_personal_hierarchy
    org, _ws, project = await ensure_personal_hierarchy(db, user)
    copy_wf = Workflow(
        user_id=user.id, project_id=project.id, organization_id=org.id,
        name=f"{head.name or wf.name} (копия)", description=head.description or "", nodes=nodes, edges=edges,
        is_active=False, is_ai=is_ai, has_telegram_trigger=has_tg, forked_from=wf.public_id,
    )
    db.add(copy_wf)
    await db.flush()
    await ensure_public_id(db, copy_wf)
    await versioning.ensure_branches(db, copy_wf)
    await db.commit()
    return {"id": copy_wf.id, "name": copy_wf.name}
