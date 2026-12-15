"""Simple Mode API: compile linear steps → same canonical Workflow graph."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import User, Workflow, WorkflowVersion, new_uuid, utcnow
from ..services.hierarchy import ensure_personal_hierarchy
from ..services.simple_mode import (
    build_graph_from_simple_steps,
    graph_to_simple_steps,
    validate_simple_steps,
)
from ..services.workflow_io import SCHEMA_VERSION
from ..services.validation import validate_workflow_graph

router = APIRouter(tags=["simple-mode"])


class SimpleCompileRequest(BaseModel):
    steps: list[dict] = Field(default_factory=list)
    name: Optional[str] = None
    description: str = ""
    save: bool = False  # if true — create draft workflow


class SimpleFromGraphRequest(BaseModel):
    nodes: list[dict] = Field(default_factory=list)
    edges: list[dict] = Field(default_factory=list)


@router.post("/simple/compile")
async def compile_simple(
    data: SimpleCompileRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Компилирует Simple steps в nodes/edges (тот же граф, что Visual)."""
    errs = validate_simple_steps(data.steps)
    if errs:
        raise HTTPException(400, detail={"code": "invalid_steps", "errors": errs})
    graph = build_graph_from_simple_steps(data.steps)
    report = validate_workflow_graph(graph["nodes"], graph["edges"])
    result = {
        "nodes": graph["nodes"],
        "edges": graph["edges"],
        "schema_version": SCHEMA_VERSION,
        "validation": report,
    }
    if not data.save:
        return result

    org, _ws, project = await ensure_personal_hierarchy(db, user)
    name = data.name or "Simple workflow"
    wf = Workflow(
        user_id=user.id,
        name=name,
        description=data.description or "",
        nodes=graph["nodes"],
        edges=graph["edges"],
        is_active=False,
        organization_id=org.id if org else None,
        project_id=project.id if project else None,
    )
    db.add(wf)
    await db.flush()
    version = WorkflowVersion(
        id=new_uuid(),
        workflow_id=wf.id,
        version_number=1,
        status="draft",
        name=name,
        description=data.description or "",
        nodes=graph["nodes"],
        edges=graph["edges"],
        definition={
            "nodes": graph["nodes"],
            "edges": graph["edges"],
            "schema_version": SCHEMA_VERSION,
            "origin": "simple_mode",
        },
        created_by=user.id,
    )
    db.add(version)
    await db.flush()
    wf.draft_version_id = version.id
    await db.commit()
    await db.refresh(wf)
    return {
        **result,
        "workflow_id": wf.id,
        "draft_version_id": version.id,
    }


@router.post("/simple/from-graph")
async def simple_from_graph(
    data: SimpleFromGraphRequest,
    user: User = Depends(get_current_user),
):
    """Best-effort: Visual graph → Simple steps (для переключения режимов)."""
    steps = graph_to_simple_steps(data.nodes, data.edges)
    return {"steps": steps, "schema_version": SCHEMA_VERSION}


@router.get("/workflows/{workflow_id}/simple")
async def workflow_as_simple(
    workflow_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wf = await db.get(Workflow, workflow_id)
    if not wf or wf.user_id != user.id:
        raise HTTPException(404, "Workflow not found")
    nodes, edges = wf.nodes or [], wf.edges or []
    if wf.draft_version_id:
        ver = await db.get(WorkflowVersion, wf.draft_version_id)
        if ver:
            nodes, edges = ver.nodes or nodes, ver.edges or edges
    return {
        "workflow_id": wf.id,
        "steps": graph_to_simple_steps(nodes, edges),
        "schema_version": SCHEMA_VERSION,
    }
