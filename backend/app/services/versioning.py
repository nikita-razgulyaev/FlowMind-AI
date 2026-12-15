"""Упрощённый Git для сценариев: рабочая копия, коммиты, ветки, переход к версии.

Словарь (как в Git, но проще):
- рабочая копия — черновик текущей ветки, то, что на холсте; «Сохранить» меняет её;
- коммит — неизменяемый снимок рабочей копии с сообщением и автором;
- ветка — имя + последний коммит + своя рабочая копия (переключение веток ничего не теряет);
- боевая версия — коммит, по которому работают триггеры (Telegram, webhook, расписание); это отдельный указатель.

Слияния нет: ветка нужна, чтобы безопасно пробовать изменения, а нужный коммит можно сделать боевым или перенести в другую ветку.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User, Workflow, WorkflowBranch, WorkflowVersion, new_uuid, utcnow
from .execution_plane import compute_plan_hash
from .limits import workflow_flags

MAIN = "main"
COMMIT_STATUSES = ("committed", "published")
_BRANCH_NAME = re.compile(r"^[\w][\w .\-]{0,39}$", re.UNICODE)


def _strip_layout(nodes: list) -> list:
    """Положение карточек на холсте не считаем изменением: перетаскивание не должно требовать коммита."""
    return [{k: v for k, v in n.items() if k != "position"} if isinstance(n, dict) else n for n in nodes or []]


def fingerprint(name: str, description: str, nodes: list, edges: list) -> str:
    payload = json.dumps(
        {"name": name or "", "description": description or "", "nodes": _strip_layout(nodes), "edges": edges or []},
        sort_keys=True, ensure_ascii=False, default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _version_fingerprint(v: WorkflowVersion) -> str:
    return fingerprint(v.name or "", v.description or "", v.nodes or [], v.edges or [])


async def _next_number(db: AsyncSession, workflow_id: int) -> int:
    last = (
        await db.execute(
            select(WorkflowVersion.version_number)
            .where(WorkflowVersion.workflow_id == workflow_id)
            .order_by(WorkflowVersion.version_number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return (last or 0) + 1


def _copy_content(dst: WorkflowVersion, *, name: str, description: str, nodes: list, edges: list) -> None:
    is_ai, has_tg = workflow_flags(nodes)
    dst.name = name
    dst.description = description or ""
    dst.nodes = json.loads(json.dumps(nodes or [], default=str))        # независимая копия, а не общий список
    dst.edges = json.loads(json.dumps(edges or [], default=str))
    dst.definition = {"nodes": dst.nodes, "edges": dst.edges}
    dst.is_ai, dst.has_telegram_trigger = is_ai, has_tg
    dst.plan_hash = compute_plan_hash(dst.nodes, dst.edges)


async def _new_draft(db: AsyncSession, wf: Workflow, branch: WorkflowBranch, *, user_id: Optional[int],
                     name: str, description: str, nodes: list, edges: list) -> WorkflowVersion:
    draft = WorkflowVersion(
        id=new_uuid(), workflow_id=wf.id, version_number=await _next_number(db, wf.id),
        status="draft", branch_id=branch.id, created_by=user_id,
    )
    _copy_content(draft, name=name, description=description, nodes=nodes, edges=edges)
    db.add(draft)
    await db.flush()
    return draft


async def ensure_branches(db: AsyncSession, wf: Workflow) -> WorkflowBranch:
    """Гарантирует, что у сценария есть ветка main и текущая рабочая копия. Старые сценарии переводятся лениво, при первом обращении."""
    branches = (await db.execute(select(WorkflowBranch).where(WorkflowBranch.workflow_id == wf.id))).scalars().all()
    if branches:
        current = next((b for b in branches if b.id == wf.current_branch_id), None) or next((b for b in branches if b.name == MAIN), branches[0])
        if wf.current_branch_id != current.id:
            wf.current_branch_id = current.id
        if not current.draft_version_id or await db.get(WorkflowVersion, current.draft_version_id) is None:
            draft = await _new_draft(db, wf, current, user_id=wf.user_id, name=wf.name, description=wf.description or "",
                                     nodes=wf.nodes or [], edges=wf.edges or [])
            current.draft_version_id = draft.id
        wf.draft_version_id = current.draft_version_id
        return current

    main = WorkflowBranch(id=new_uuid(), workflow_id=wf.id, name=MAIN, created_by=wf.user_id)
    db.add(main)
    await db.flush()

    versions = (
        await db.execute(select(WorkflowVersion).where(WorkflowVersion.workflow_id == wf.id).order_by(WorkflowVersion.version_number))
    ).scalars().all()
    prev: Optional[str] = None
    for v in versions:
        if v.status == "draft":
            continue
        v.branch_id = main.id
        v.parent_version_id = prev
        if not v.message:
            v.message = "Боевая версия" if v.status == "published" else "Версия"
        prev = v.id
    main.head_version_id = prev

    draft = await db.get(WorkflowVersion, wf.draft_version_id) if wf.draft_version_id else None
    if draft is None or draft.status != "draft":
        draft = await _new_draft(db, wf, main, user_id=wf.user_id, name=wf.name, description=wf.description or "",
                                 nodes=wf.nodes or [], edges=wf.edges or [])
    else:
        draft.branch_id = main.id
    for v in versions:                       # остатки старых черновиков больше не нужны
        if v.status == "draft" and v.id != draft.id:
            v.status = "archived"
    main.draft_version_id = draft.id
    wf.draft_version_id = draft.id
    wf.current_branch_id = main.id
    await db.flush()
    return main


async def get_branch(db: AsyncSession, wf: Workflow, branch_id: str) -> WorkflowBranch:
    b = await db.get(WorkflowBranch, branch_id)
    if not b or b.workflow_id != wf.id:
        raise HTTPException(404, "Ветка не найдена")
    return b


async def current_draft(db: AsyncSession, wf: Workflow) -> WorkflowVersion:
    branch = await ensure_branches(db, wf)
    draft = await db.get(WorkflowVersion, branch.draft_version_id)
    assert draft is not None
    return draft


def sync_working_copy(wf: Workflow, draft: WorkflowVersion) -> None:
    """Содержимое рабочей копии зеркалится в сам сценарий: так редактор и запуски видят одно и то же."""
    wf.name = draft.name or wf.name
    wf.description = draft.description or ""
    wf.nodes = draft.nodes or []
    wf.edges = draft.edges or []
    wf.is_ai, wf.has_telegram_trigger = workflow_flags(wf.nodes)
    wf.draft_version_id = draft.id


async def has_uncommitted(db: AsyncSession, branch: WorkflowBranch) -> bool:
    draft = await db.get(WorkflowVersion, branch.draft_version_id) if branch.draft_version_id else None
    if draft is None:
        return False
    head = await db.get(WorkflowVersion, branch.head_version_id) if branch.head_version_id else None
    if head is None:
        return bool(draft.nodes)            # первый коммит ещё не сделан: изменения есть, если что-то нарисовано
    return _version_fingerprint(draft) != _version_fingerprint(head)


async def commit(db: AsyncSession, wf: Workflow, user: User, message: str) -> WorkflowVersion:
    message = (message or "").strip()
    if not message:
        raise HTTPException(400, detail={"code": "message_required", "message": "Опишите, что изменилось"})
    if len(message) > 500:
        raise HTTPException(400, detail={"code": "message_too_long", "message": "Сообщение не длиннее 500 символов"})
    branch = await ensure_branches(db, wf)
    if not await has_uncommitted(db, branch):
        raise HTTPException(409, detail={"code": "nothing_to_commit", "message": "Нет изменений для фиксации"})
    draft = await db.get(WorkflowVersion, branch.draft_version_id)
    snap = WorkflowVersion(
        id=new_uuid(), workflow_id=wf.id, version_number=await _next_number(db, wf.id), status="committed",
        branch_id=branch.id, parent_version_id=branch.head_version_id, message=message, created_by=user.id,
    )
    _copy_content(snap, name=draft.name or wf.name, description=draft.description or "", nodes=draft.nodes or [], edges=draft.edges or [])
    db.add(snap)
    await db.flush()
    branch.head_version_id = snap.id
    return snap


async def commit_or_head(db: AsyncSession, wf: Workflow, user: User, message: str) -> WorkflowVersion:
    """Для публикации: если рабочая копия уже совпадает с последним коммитом, берём его, иначе делаем новый коммит."""
    branch = await ensure_branches(db, wf)
    if branch.head_version_id and not await has_uncommitted(db, branch):
        return await db.get(WorkflowVersion, branch.head_version_id)
    return await commit(db, wf, user, message)


async def checkout(db: AsyncSession, wf: Workflow, version_id: str, *, discard_changes: bool = False) -> WorkflowVersion:
    """Переход к версии: её содержимое становится рабочей копией текущей ветки. История не меняется, ничего не удаляется."""
    version = await db.get(WorkflowVersion, version_id)
    if not version or version.workflow_id != wf.id or version.status not in COMMIT_STATUSES:
        raise HTTPException(404, "Версия не найдена")
    branch = await ensure_branches(db, wf)
    if not discard_changes and await has_uncommitted(db, branch):
        raise HTTPException(409, detail={"code": "uncommitted_changes",
                                         "message": "В рабочей копии есть незафиксированные изменения: зафиксируйте их или откажитесь от них"})
    draft = await db.get(WorkflowVersion, branch.draft_version_id)
    _copy_content(draft, name=version.name or wf.name, description=version.description or "", nodes=version.nodes or [], edges=version.edges or [])
    draft.updated_at = utcnow()
    sync_working_copy(wf, draft)
    return draft


def _check_branch_name(name: str) -> str:
    name = (name or "").strip()
    if not _BRANCH_NAME.match(name):
        raise HTTPException(400, detail={"code": "bad_branch_name", "message": "Название ветки: до 40 символов, буквы, цифры, пробел, точка, дефис"})
    return name


async def create_branch(db: AsyncSession, wf: Workflow, user: User, name: str, from_version_id: Optional[str] = None) -> WorkflowBranch:
    name = _check_branch_name(name)
    current = await ensure_branches(db, wf)
    exists = (await db.execute(select(WorkflowBranch.id).where(WorkflowBranch.workflow_id == wf.id, WorkflowBranch.name == name))).first()
    if exists:
        raise HTTPException(409, detail={"code": "branch_exists", "message": "Ветка с таким названием уже есть"})
    if from_version_id:
        base = await db.get(WorkflowVersion, from_version_id)
        if not base or base.workflow_id != wf.id or base.status not in COMMIT_STATUSES:
            raise HTTPException(404, "Версия не найдена")
        head_id, src = base.id, base
        content = dict(name=base.name or wf.name, description=base.description or "", nodes=base.nodes or [], edges=base.edges or [])
    else:
        # как «git checkout -b»: новая ветка начинается с того, что сейчас на холсте, вместе с несохранёнными в историю правками
        head_id = current.head_version_id
        src = await db.get(WorkflowVersion, current.draft_version_id)
        content = dict(name=src.name or wf.name, description=src.description or "", nodes=src.nodes or [], edges=src.edges or [])
    branch = WorkflowBranch(id=new_uuid(), workflow_id=wf.id, name=name, head_version_id=head_id, created_by=user.id)
    db.add(branch)
    await db.flush()
    draft = await _new_draft(db, wf, branch, user_id=user.id, **content)
    branch.draft_version_id = draft.id
    return branch


async def switch_branch(db: AsyncSession, wf: Workflow, branch: WorkflowBranch) -> WorkflowVersion:
    await ensure_branches(db, wf)
    draft = await db.get(WorkflowVersion, branch.draft_version_id) if branch.draft_version_id else None
    if draft is None:
        head = await db.get(WorkflowVersion, branch.head_version_id) if branch.head_version_id else None
        base = head or wf
        draft = await _new_draft(db, wf, branch, user_id=wf.user_id, name=base.name, description=base.description or "",
                                 nodes=base.nodes or [], edges=base.edges or [])
        branch.draft_version_id = draft.id
    wf.current_branch_id = branch.id
    sync_working_copy(wf, draft)
    return draft


async def delete_branch(db: AsyncSession, wf: Workflow, branch: WorkflowBranch) -> None:
    current = await ensure_branches(db, wf)
    if branch.id == current.id:
        raise HTTPException(409, detail={"code": "branch_is_current", "message": "Нельзя удалить ветку, которая открыта сейчас"})
    if branch.name == MAIN:
        raise HTTPException(409, detail={"code": "branch_is_main", "message": "Ветку main удалить нельзя"})
    draft = await db.get(WorkflowVersion, branch.draft_version_id) if branch.draft_version_id else None
    await db.delete(branch)
    if draft is not None and draft.status == "draft":
        await db.delete(draft)           # коммиты ветки остаются в истории


async def log(db: AsyncSession, head_id: Optional[str], limit: int = 100) -> list[WorkflowVersion]:
    """История ветки: от последнего коммита назад по родителям, включая то, что было до ответвления."""
    out: list[WorkflowVersion] = []
    seen: set[str] = set()
    cur = head_id
    while cur and cur not in seen and len(out) < limit:
        seen.add(cur)
        v = await db.get(WorkflowVersion, cur)
        if v is None:
            break
        out.append(v)
        cur = v.parent_version_id
    return out


async def publish_commit(db: AsyncSession, wf: Workflow, version: WorkflowVersion) -> None:
    """Сделать коммит боевым: триггеры начнут работать по нему."""
    version.status = "published"
    version.published_at = utcnow()
    wf.published_version_id = version.id
