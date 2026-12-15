"""Scoped variables: Organization → Workspace → Project (Stage 3).

Resolve order (higher priority last): organization, then workspace, then project.
Secrets never returned in plain resolve for execution context unless explicitly allowed
by Credential path (Stage 3: non-secret values only in context.vars).
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Variable, new_uuid, utcnow


async def list_variables(
    db: AsyncSession,
    *,
    organization_id: str,
    workspace_id: Optional[str] = None,
    project_id: Optional[str] = None,
    include_secrets: bool = False,
) -> list[Variable]:
    q = select(Variable).where(Variable.organization_id == organization_id)
    if project_id:
        q = q.where(
            (Variable.project_id == project_id)
            | ((Variable.workspace_id == workspace_id) & (Variable.project_id.is_(None)))
            | ((Variable.workspace_id.is_(None)) & (Variable.project_id.is_(None)))
        )
    elif workspace_id:
        q = q.where(
            ((Variable.workspace_id == workspace_id) & (Variable.project_id.is_(None)))
            | ((Variable.workspace_id.is_(None)) & (Variable.project_id.is_(None)))
        )
    else:
        q = q.where(Variable.workspace_id.is_(None), Variable.project_id.is_(None))
    rows = (await db.execute(q.order_by(Variable.key))).scalars().all()
    if not include_secrets:
        return [r for r in rows if not r.is_secret]
    return list(rows)


async def resolve_variables(
    db: AsyncSession,
    *,
    organization_id: Optional[str],
    workspace_id: Optional[str] = None,
    project_id: Optional[str] = None,
) -> dict[str, Any]:
    """Плоский dict key→value: project перекрывает workspace перекрывает org. Секреты пропускаются."""
    if not organization_id:
        return {}
    q = select(Variable).where(
        Variable.organization_id == organization_id,
        Variable.is_secret.is_(False),
    )
    rows = (await db.execute(q)).scalars().all()
    # priority: org=0, workspace=1, project=2
    layered: dict[str, tuple[int, Any]] = {}
    for r in rows:
        if r.scope == "project" and r.project_id == project_id:
            prio = 2
        elif r.scope == "workspace" and r.workspace_id == workspace_id and not r.project_id:
            prio = 1
        elif r.scope == "organization" and not r.workspace_id and not r.project_id:
            prio = 0
        else:
            # также принимаем по фактическим FK
            if r.project_id and r.project_id == project_id:
                prio = 2
            elif r.workspace_id and r.workspace_id == workspace_id and not r.project_id:
                prio = 1
            elif not r.workspace_id and not r.project_id:
                prio = 0
            else:
                continue
        prev = layered.get(r.key)
        if prev is None or prio >= prev[0]:
            layered[r.key] = (prio, r.value)
    return {k: v for k, (_, v) in layered.items()}


async def upsert_variable(
    db: AsyncSession,
    *,
    organization_id: str,
    key: str,
    value: Any,
    scope: str = "project",
    workspace_id: Optional[str] = None,
    project_id: Optional[str] = None,
    is_secret: bool = False,
    description: str = "",
    created_by: Optional[int] = None,
) -> Variable:
    if scope not in ("organization", "workspace", "project"):
        raise ValueError("scope must be organization|workspace|project")
    if scope == "organization":
        workspace_id = None
        project_id = None
    elif scope == "workspace":
        project_id = None
        if not workspace_id:
            raise ValueError("workspace_id required for workspace scope")
    elif scope == "project" and not project_id:
        raise ValueError("project_id required for project scope")

    q = select(Variable).where(
        Variable.organization_id == organization_id,
        Variable.key == key,
    )
    if project_id:
        q = q.where(Variable.project_id == project_id)
    elif workspace_id:
        q = q.where(Variable.workspace_id == workspace_id, Variable.project_id.is_(None))
    else:
        q = q.where(Variable.workspace_id.is_(None), Variable.project_id.is_(None))

    existing = (await db.execute(q)).scalar_one_or_none()
    if existing:
        existing.value = value
        existing.is_secret = is_secret
        existing.description = description or existing.description
        existing.scope = scope
        existing.updated_at = utcnow()
        await db.flush()
        return existing

    var = Variable(
        id=new_uuid(),
        organization_id=organization_id,
        workspace_id=workspace_id,
        project_id=project_id,
        scope=scope,
        key=key,
        value=value,
        is_secret=is_secret,
        description=description or "",
        created_by=created_by,
    )
    db.add(var)
    await db.flush()
    return var


async def delete_variable(db: AsyncSession, variable_id: str, organization_id: str) -> bool:
    var = await db.get(Variable, variable_id)
    if not var or var.organization_id != organization_id:
        return False
    await db.delete(var)
    await db.flush()
    return True
