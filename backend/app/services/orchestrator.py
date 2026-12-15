"""Базовый Orchestrator (Этап 2).

Не заменяет полностью текущий WorkflowEngine, а координирует:
- привязку Execution к версии Workflow;
- запись NodeExecution / Attempt;
- outbox-события;
- политику retry на уровне узла;
- переход в Waiting / resume;
- DLQ при исчерпании попыток.

Полный вынос исполнения в отдельный Worker-пул + брокер — следующий этап инфраструктуры.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Execution, Workflow, WorkflowVersion, utcnow
from .execution_plane import (
    STATUS_FAILED,
    STATUS_RUNNING,
    STATUS_WAITING,
    complete_node_execution,
    default_retry_policy,
    enqueue_outbox,
    mark_execution_waiting,
    publish_pending_outbox,
    retry_node_execution,
    send_to_dlq,
    start_node_execution,
)

log = logging.getLogger("flowmind.orchestrator")


async def resolve_execution_graph(db: AsyncSession, workflow: Workflow, execution: Execution) -> tuple[list, list, Optional[str]]:
    """Возвращает (nodes, edges, version_id) для данного запуска."""
    version_id = execution.workflow_version_id or getattr(workflow, "published_version_id", None) or getattr(workflow, "draft_version_id", None)
    nodes, edges = workflow.nodes or [], workflow.edges or []
    if version_id:
        ver = await db.get(WorkflowVersion, version_id)
        if ver:
            nodes = ver.nodes or nodes
            edges = ver.edges or edges
            if not execution.workflow_version_id:
                execution.workflow_version_id = ver.id
    return nodes, edges, version_id


async def run_node_with_retry(
    db: AsyncSession,
    execution: Execution,
    node: dict,
    handler,
    *,
    max_attempts: Optional[int] = None,
) -> Any:
    """Выполняет handler() с retry_policy узла и фиксацией Attempt."""
    config = node.get("config") or {}
    policy = default_retry_policy(config)
    attempts_limit = max_attempts if max_attempts is not None else policy["max_attempts"]
    backoff = policy["backoff_seconds"]

    node_exec, attempt = await start_node_execution(
        db, execution, str(node["id"]), input_data=config,
    )
    last_error = None
    result = None

    for attempt_no in range(1, max(1, attempts_limit) + 1):
        if attempt_no > 1:
            new_attempt = await retry_node_execution(db, node_exec, input_data=config, max_attempts=attempts_limit)
            if new_attempt is None:
                break
            attempt = new_attempt
            await asyncio.sleep(min(backoff * (2 ** (attempt_no - 2)), 30))

        try:
            result = await handler()
            # Ошибки в стиле движка (строка "HTTP Error: ...")
            from ..worker import is_error_output
            if is_error_output(result):
                last_error = str(result)
                await complete_node_execution(
                    db, node_exec, attempt,
                    error=last_error, error_code="NODE_ERROR",
                )
                # transient?
                if attempt_no < attempts_limit and _is_retryable_error(last_error, policy):
                    continue
                return result
            await complete_node_execution(db, node_exec, attempt, output_data=result)
            return result
        except Exception as exc:
            last_error = str(exc)
            await complete_node_execution(
                db, node_exec, attempt,
                error=last_error, error_code=type(exc).__name__,
            )
            if attempt_no < attempts_limit and _is_retryable_error(last_error, policy):
                continue
            raise

    if last_error:
        await send_to_dlq(
            db,
            aggregate_type="node_execution",
            aggregate_id=node_exec.id,
            reason=f"retries_exhausted: {last_error[:500]}",
            payload={"node_id": node["id"], "execution_id": execution.id},
        )
    return result


def _is_retryable_error(message: str, policy: dict) -> bool:
    msg = (message or "").lower()
    retry_on = policy.get("retry_on") or []
    mapping = {
        "timeout": ("timeout", "timed out", "time out"),
        "rate_limit": ("rate limit", "429", "too many requests"),
        "remote_unavailable": ("502", "503", "504", "unavailable", "connection reset", "connect error"),
    }
    for key in retry_on:
        for token in mapping.get(key, (key,)):
            if token in msg:
                return True
    return False


async def resume_execution(
    db: AsyncSession,
    execution: Execution,
    *,
    trigger_data: Optional[dict] = None,
) -> Execution:
    """Возобновляет Execution из Waiting (ручной resume / событие)."""
    if execution.status != STATUS_WAITING and execution.status != "waiting":
        return execution
    execution.status = STATUS_RUNNING
    await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(execution.id),
        event_type="execution.resumed",
        payload={"trigger": trigger_data or {}},
    )
    await db.flush()
    return execution
