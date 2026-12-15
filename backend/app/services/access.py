"""Кто что может делать со сценарием: владелец, редактор, зритель."""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User, Workflow, WorkflowCollaborator

OWNER, EDITOR, VIEWER = "owner", "editor", "viewer"


async def collaborator_role(db: AsyncSession, workflow_id: int, user_id: int) -> Optional[str]:
    return (
        await db.execute(
            select(WorkflowCollaborator.role).where(WorkflowCollaborator.workflow_id == workflow_id, WorkflowCollaborator.user_id == user_id)
        )
    ).scalar_one_or_none()


async def role_for(db: AsyncSession, user: User, wf: Workflow) -> Optional[str]:
    if wf.user_id == user.id:
        return OWNER
    return await collaborator_role(db, wf.id, user.id)


async def load_for_edit(db: AsyncSession, user: User, workflow_id: int, *, lock: bool = False) -> tuple[Workflow, str]:
    """Сценарий для правки: владелец или редактор. Для остальных он «не существует» (404), чтобы не раскрывать, что он есть."""
    wf = None
    if lock:
        try:
            wf = (await db.execute(select(Workflow).where(Workflow.id == workflow_id).with_for_update())).scalar_one_or_none()
        except Exception:
            wf = await db.get(Workflow, workflow_id)
    else:
        wf = await db.get(Workflow, workflow_id)
    role = await role_for(db, user, wf) if wf else None
    if role not in (OWNER, EDITOR):
        raise HTTPException(404, "Workflow not found")
    return wf, role


async def load_for_owner(db: AsyncSession, user: User, workflow_id: int) -> Workflow:
    wf = await db.get(Workflow, workflow_id)
    if not wf or wf.user_id != user.id:
        raise HTTPException(404, "Workflow not found")
    return wf
