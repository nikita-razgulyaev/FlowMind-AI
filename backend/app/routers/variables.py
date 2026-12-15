"""CRUD переменных Organization / Workspace / Project (Stage 3)."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import OrganizationMembership, Project, User, Workspace
from ..services import variables as var_svc

router = APIRouter(tags=["variables"])


class VariableIn(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    value: Any = None
    scope: str = "project"  # organization | workspace | project
    organization_id: Optional[str] = None
    workspace_id: Optional[str] = None
    project_id: Optional[str] = None
    is_secret: bool = False
    description: str = ""


class VariableOut(BaseModel):
    id: str
    key: str
    value: Any = None
    scope: str
    organization_id: str
    workspace_id: Optional[str] = None
    project_id: Optional[str] = None
    is_secret: bool = False
    description: str = ""


async def _user_org_ids(db: AsyncSession, user: User) -> set[str]:
    from sqlalchemy import select
    rows = (
        await db.execute(
            select(OrganizationMembership.organization_id).where(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.status == "active",
            )
        )
    ).scalars().all()
    return set(rows)


@router.get("/variables", response_model=list[VariableOut])
async def list_vars(
    organization_id: str,
    workspace_id: Optional[str] = None,
    project_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    orgs = await _user_org_ids(db, user)
    if organization_id not in orgs and user.role != "admin":
        raise HTTPException(403, "Forbidden")
    rows = await var_svc.list_variables(
        db,
        organization_id=organization_id,
        workspace_id=workspace_id,
        project_id=project_id,
        include_secrets=False,
    )
    return [
        VariableOut(
            id=r.id,
            key=r.key,
            value=None if r.is_secret else r.value,
            scope=r.scope,
            organization_id=r.organization_id,
            workspace_id=r.workspace_id,
            project_id=r.project_id,
            is_secret=r.is_secret,
            description=r.description or "",
        )
        for r in rows
    ]


@router.post("/variables", response_model=VariableOut)
async def create_or_update_var(
    data: VariableIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    org_id = data.organization_id
    if not org_id:
        raise HTTPException(400, "organization_id required")
    orgs = await _user_org_ids(db, user)
    if org_id not in orgs and user.role != "admin":
        raise HTTPException(403, "Forbidden")
    try:
        var = await var_svc.upsert_variable(
            db,
            organization_id=org_id,
            key=data.key,
            value=data.value,
            scope=data.scope,
            workspace_id=data.workspace_id,
            project_id=data.project_id,
            is_secret=data.is_secret,
            description=data.description,
            created_by=user.id,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    await db.commit()
    await db.refresh(var)
    return VariableOut(
        id=var.id,
        key=var.key,
        value=None if var.is_secret else var.value,
        scope=var.scope,
        organization_id=var.organization_id,
        workspace_id=var.workspace_id,
        project_id=var.project_id,
        is_secret=var.is_secret,
        description=var.description or "",
    )


@router.delete("/variables/{variable_id}")
async def remove_var(
    variable_id: str,
    organization_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    orgs = await _user_org_ids(db, user)
    if organization_id not in orgs and user.role != "admin":
        raise HTTPException(403, "Forbidden")
    ok = await var_svc.delete_variable(db, variable_id, organization_id)
    if not ok:
        raise HTTPException(404, "Variable not found")
    await db.commit()
    return {"ok": True}


@router.get("/variables/mine")
async def mine_vars(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Переменные личного org/workspace/project текущего пользователя (удобно для UI)."""
    from ..services.hierarchy import ensure_personal_hierarchy
    org, ws, project = await ensure_personal_hierarchy(db, user)
    rows = await var_svc.list_variables(
        db,
        organization_id=org.id,
        workspace_id=ws.id if ws else None,
        project_id=project.id if project else None,
        include_secrets=False,
    )
    # include org-level only listing might miss - also list all scopes under org
    from sqlalchemy import select
    from ..models import Variable
    all_rows = (
        await db.execute(
            select(Variable).where(Variable.organization_id == org.id).order_by(Variable.scope, Variable.key)
        )
    ).scalars().all()
    visible = [r for r in all_rows if not r.is_secret]
    return {
        "organization_id": org.id,
        "workspace_id": ws.id if ws else None,
        "project_id": project.id if project else None,
        "items": [
            {
                "id": r.id,
                "key": r.key,
                "value": r.value,
                "scope": r.scope,
                "organization_id": r.organization_id,
                "workspace_id": r.workspace_id,
                "project_id": r.project_id,
                "is_secret": r.is_secret,
                "description": r.description or "",
            }
            for r in visible
        ],
    }


@router.post("/variables/mine")
async def mine_upsert(
    data: VariableIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Upsert переменной в личную иерархию; scope по умолчанию project."""
    from ..services.hierarchy import ensure_personal_hierarchy
    org, ws, project = await ensure_personal_hierarchy(db, user)
    scope = data.scope or "project"
    var = await var_svc.upsert_variable(
        db,
        organization_id=org.id,
        key=data.key,
        value=data.value,
        scope=scope,
        workspace_id=ws.id if scope in ("workspace", "project") and ws else None,
        project_id=project.id if scope == "project" and project else None,
        is_secret=data.is_secret,
        description=data.description or "",
        created_by=user.id,
    )
    await db.commit()
    await db.refresh(var)
    return VariableOut(
        id=var.id,
        key=var.key,
        value=None if var.is_secret else var.value,
        scope=var.scope,
        organization_id=var.organization_id,
        workspace_id=var.workspace_id,
        project_id=var.project_id,
        is_secret=var.is_secret,
        description=var.description or "",
    )
