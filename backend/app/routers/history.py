"""История сценария как в Git, но проще: коммиты, ветки, переход к версии."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import User, Workflow, WorkflowBranch
from ..schemas import WorkflowResponse
from ..services import access, versioning
from ..services.collab import hub

router = APIRouter()


class CommitIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)


class CheckoutIn(BaseModel):
    version_id: str
    discard_changes: bool = False


class BranchIn(BaseModel):
    name: str
    from_version_id: Optional[str] = None


def _display(user: Optional[User]) -> Optional[dict]:
    if user is None:
        return None
    return {"id": user.id, "name": (user.name or "").strip() or user.email.split("@")[0]}


async def _authors(db: AsyncSession, versions) -> dict[int, User]:
    ids = {v.created_by for v in versions if v.created_by}
    if not ids:
        return {}
    rows = (await db.execute(select(User).where(User.id.in_(ids)))).scalars().all()
    return {u.id: u for u in rows}


def _commit_dto(v, wf: Workflow, branch_names: dict[str, str], authors: dict[int, User], head_id: Optional[str]) -> dict:
    return {
        "id": v.id,
        "number": v.version_number,
        "message": v.message or "",
        "author": _display(authors.get(v.created_by)),
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "parent_id": v.parent_version_id,
        "branch_id": v.branch_id,
        "branch_name": branch_names.get(v.branch_id or ""),
        "is_head": v.id == head_id,
        "is_live": v.id == wf.published_version_id,         # боевая версия: по ней работают триггеры
    }


async def _workflow_dto(db: AsyncSession, wf: Workflow, role: str) -> Workflow:
    await db.commit()
    await db.refresh(wf)
    wf.my_role = role
    await hub.invalidate(wf.id, "working_copy_replaced")      # рабочая копия подменена: открытые редакторы перезагрузят её
    return wf


@router.get("/workflows/{workflow_id}/history")
async def get_history(workflow_id: int, branch_id: Optional[str] = None, limit: int = 100,
                      user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf, role = await access.load_for_edit(db, user, workflow_id)
    current = await versioning.ensure_branches(db, wf)
    await db.commit()
    branches = (await db.execute(select(WorkflowBranch).where(WorkflowBranch.workflow_id == wf.id).order_by(WorkflowBranch.created_at))).scalars().all()
    shown = next((b for b in branches if b.id == branch_id), None) or current
    commits = await versioning.log(db, shown.head_version_id, limit=max(1, min(limit, 300)))
    authors = await _authors(db, commits)
    names = {b.id: b.name for b in branches}
    return {
        "my_role": role,
        "current_branch_id": current.id,
        "shown_branch_id": shown.id,
        "published_version_id": wf.published_version_id,
        "has_uncommitted": await versioning.has_uncommitted(db, current),
        "branches": [
            {"id": b.id, "name": b.name, "head_version_id": b.head_version_id, "is_current": b.id == current.id}
            for b in branches
        ],
        "commits": [_commit_dto(v, wf, names, authors, shown.head_version_id) for v in commits],
    }


@router.post("/workflows/{workflow_id}/commits")
async def create_commit(workflow_id: int, data: CommitIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """«Зафиксировать»: снимок рабочей копии с сообщением. Без изменений снимок не создаётся."""
    wf, _role = await access.load_for_edit(db, user, workflow_id, lock=True)
    snap = await versioning.commit(db, wf, user, data.message)
    await db.commit()
    branches = {b.id: b.name for b in (await db.execute(select(WorkflowBranch).where(WorkflowBranch.workflow_id == wf.id))).scalars().all()}
    return _commit_dto(snap, wf, branches, {user.id: user}, snap.id)


@router.post("/workflows/{workflow_id}/checkout", response_model=WorkflowResponse)
async def checkout_version(workflow_id: int, data: CheckoutIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """«Перейти к версии»: её содержимое становится рабочей копией. История не меняется."""
    wf, role = await access.load_for_edit(db, user, workflow_id, lock=True)
    await versioning.checkout(db, wf, data.version_id, discard_changes=data.discard_changes)
    return await _workflow_dto(db, wf, role)


@router.post("/workflows/{workflow_id}/discard-changes", response_model=WorkflowResponse)
async def discard_changes(workflow_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Отказаться от незафиксированных изменений: вернуть рабочую копию к последнему коммиту ветки."""
    from fastapi import HTTPException
    wf, role = await access.load_for_edit(db, user, workflow_id, lock=True)
    branch = await versioning.ensure_branches(db, wf)
    if not branch.head_version_id:
        raise HTTPException(409, detail={"code": "no_commits", "message": "В этой ветке ещё нет коммитов, возвращаться не к чему"})
    await versioning.checkout(db, wf, branch.head_version_id, discard_changes=True)
    return await _workflow_dto(db, wf, role)


@router.post("/workflows/{workflow_id}/branches", response_model=WorkflowResponse)
async def create_branch(workflow_id: int, data: BranchIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Создаёт ветку и сразу переключается на неё."""
    wf, role = await access.load_for_edit(db, user, workflow_id, lock=True)
    branch = await versioning.create_branch(db, wf, user, data.name, data.from_version_id)
    await versioning.switch_branch(db, wf, branch)
    return await _workflow_dto(db, wf, role)


@router.post("/workflows/{workflow_id}/branches/{branch_id}/switch", response_model=WorkflowResponse)
async def switch_branch(workflow_id: int, branch_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Переключение веток ничего не теряет: у каждой ветки своя рабочая копия."""
    wf, role = await access.load_for_edit(db, user, workflow_id, lock=True)
    branch = await versioning.get_branch(db, wf, branch_id)
    await versioning.switch_branch(db, wf, branch)
    return await _workflow_dto(db, wf, role)


@router.delete("/workflows/{workflow_id}/branches/{branch_id}")
async def delete_branch(workflow_id: int, branch_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf, _role = await access.load_for_edit(db, user, workflow_id, lock=True)
    branch = await versioning.get_branch(db, wf, branch_id)
    await versioning.delete_branch(db, wf, branch)
    await db.commit()
    return {"ok": True}
