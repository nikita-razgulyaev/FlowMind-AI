"""Subworkflow: дочерний Execution с parent_execution_id (Stage 3).

Один граф-модель: subworkflow — узел, который запускает другой Workflow Version.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Execution, Workflow, WorkflowVersion, utcnow
from .execution_plane import STATUS_COMPLETED, STATUS_FAILED, STATUS_RUNNING, enqueue_outbox

log = logging.getLogger("flowmind.subworkflow")


async def resolve_subworkflow_target(
    db: AsyncSession,
    config: dict,
    *,
    organization_id: Optional[str] = None,
) -> tuple[Optional[Workflow], Optional[WorkflowVersion], Optional[str]]:
    """Возвращает (workflow, version, error)."""
    cfg = config or {}
    version_id = cfg.get("workflow_version_id")
    workflow_id = cfg.get("workflow_id")

    if version_id:
        ver = await db.get(WorkflowVersion, str(version_id))
        if not ver:
            return None, None, f"workflow_version not found: {version_id}"
        wf = await db.get(Workflow, ver.workflow_id)
        if not wf:
            return None, None, "workflow not found for version"
        if organization_id and getattr(wf, "organization_id", None) and wf.organization_id != organization_id:
            return None, None, "subworkflow belongs to another organization"
        return wf, ver, None

    if workflow_id is not None:
        wf = await db.get(Workflow, int(workflow_id) if str(workflow_id).isdigit() else workflow_id)
        if not wf:
            return None, None, f"workflow not found: {workflow_id}"
        if organization_id and getattr(wf, "organization_id", None) and wf.organization_id != organization_id:
            return None, None, "subworkflow belongs to another organization"
        vid = wf.published_version_id or wf.draft_version_id
        ver = await db.get(WorkflowVersion, vid) if vid else None
        if not ver and (wf.nodes or wf.edges):
            # legacy: version pointer отсутствует — исполняем legacy graph
            return wf, None, None
        if not ver:
            return None, None, "no published/draft version for subworkflow"
        return wf, ver, None

    return None, None, "subworkflow config requires workflow_id or workflow_version_id"


async def start_child_execution(
    db: AsyncSession,
    *,
    parent: Execution,
    workflow: Workflow,
    version: Optional[WorkflowVersion],
    input_data: Any,
    source: str = "subworkflow",
) -> Execution:
    child = Execution(
        user_id=parent.user_id,
        workflow_id=workflow.id,
        workflow_version_id=version.id if version else parent.workflow_version_id,
        organization_id=parent.organization_id or getattr(workflow, "organization_id", None),
        project_id=parent.project_id or getattr(workflow, "project_id", None),
        status=STATUS_RUNNING,
        source=source,
        is_ai=bool(getattr(workflow, "is_ai", False) or (version and version.is_ai)),
        trigger_data=input_data if isinstance(input_data, dict) else {"input": input_data},
        parent_execution_id=parent.id,
        correlation_id=parent.correlation_id,
        started_at=utcnow(),
    )
    db.add(child)
    await db.flush()
    await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(child.id),
        event_type="execution.started",
        payload={
            "parent_execution_id": parent.id,
            "workflow_id": workflow.id,
            "workflow_version_id": child.workflow_version_id,
        },
    )
    return child


async def wait_child_result(db: AsyncSession, child_id: int, *, timeout_hint: Optional[int] = None) -> Execution:
    """В синхронном MVP worker ждёт child через runner; здесь — загрузка актуального состояния."""
    child = await db.get(Execution, child_id)
    if not child:
        raise ValueError(f"child execution {child_id} not found")
    return child


def child_output(child: Execution) -> Any:
    if child.result is not None:
        return child.result
    if child.status in (STATUS_COMPLETED, "success"):
        return {"status": "completed"}
    return {"status": child.status, "error": True}
