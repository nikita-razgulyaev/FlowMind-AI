"""Replay: новый Execution на базе исходного (Stage 3).

Modes:
  - full: с начала
  - from_node: с указанного node_id (upstream outputs могут быть reuse)
  - failed_only: только неуспешные узлы (best-effort; иначе full)

Не перезаписывает историю исходного Execution. parent_execution_id = source.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Execution, NodeExecution, Workflow, WorkflowVersion, utcnow
from .execution_plane import STATUS_PENDING, STATUS_RUNNING, enqueue_outbox

log = logging.getLogger("flowmind.replay")


async def create_replay_execution(
    db: AsyncSession,
    source: Execution,
    *,
    mode: str = "full",
    from_node_id: Optional[str] = None,
    override_input: Optional[dict] = None,
    reuse_upstream: bool = True,
) -> tuple[Execution, dict]:
    """
    Создаёт новый Execution. Возвращает (execution, meta).
    meta: {mode, reused_node_ids, source_execution_id}
    """
    mode = (mode or "full").lower()
    if mode not in ("full", "from_node", "failed_only"):
        mode = "full"

    trigger = override_input if override_input is not None else (source.trigger_data or {})
    child = Execution(
        user_id=source.user_id,
        workflow_id=source.workflow_id,
        workflow_version_id=source.workflow_version_id,
        organization_id=source.organization_id,
        project_id=source.project_id,
        status=STATUS_PENDING,
        source="replay",
        is_ai=source.is_ai,
        trigger_data=trigger,
        parent_execution_id=source.id,
        correlation_id=source.correlation_id,
        started_at=utcnow(),
    )
    db.add(child)
    await db.flush()

    reused: list[str] = []
    seed_context: dict[str, Any] = {}

    if reuse_upstream and mode in ("from_node", "failed_only"):
        rows = (
            await db.execute(
                select(NodeExecution).where(
                    NodeExecution.execution_id == source.id,
                    NodeExecution.status.in_(("completed", "success")),
                )
            )
        ).scalars().all()
        completed_map = {r.node_id: r for r in rows}

        if mode == "from_node" and from_node_id:
            # reuse всех completed кроме самого from_node и его downstream — упрощённо: reuse всех completed
            for nid, ne in completed_map.items():
                if nid == from_node_id:
                    continue
                seed_context[nid] = ne.output_data
                reused.append(nid)
        elif mode == "failed_only":
            for nid, ne in completed_map.items():
                seed_context[nid] = ne.output_data
                reused.append(nid)

    meta = {
        "mode": mode,
        "from_node_id": from_node_id,
        "reused_node_ids": reused,
        "source_execution_id": source.id,
        "seed_context": seed_context,
    }
    # сохраняем meta в result временно как plan hint (worker может прочитать)
    child.result = {"_replay": {k: v for k, v in meta.items() if k != "seed_context"}, "seed_context": seed_context}
    await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(child.id),
        event_type="execution.replay_created",
        payload={
            "source_execution_id": source.id,
            "mode": mode,
            "from_node_id": from_node_id,
        },
    )
    await db.flush()
    return child, meta


async def get_source_node_outputs(db: AsyncSession, execution_id: int) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(NodeExecution).where(
                NodeExecution.execution_id == execution_id,
                NodeExecution.status.in_(("completed", "success")),
            )
        )
    ).scalars().all()
    return {r.node_id: r.output_data for r in rows}
