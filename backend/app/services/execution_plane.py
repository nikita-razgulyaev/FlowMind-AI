"""Execution Plane helpers: NodeExecution, Attempts, Outbox, checkpoints, retries.

Этап 2: мощное ядро без ломки текущего UX.
Worker по-прежнему может выполнять граф синхронно, но каждое исполнение узла
фиксируется как NodeExecution + Attempt; события уходят в transactional outbox.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import (
    Execution,
    NodeExecution,
    NodeExecutionAttempt,
    OutboxEvent,
    WorkflowVersion,
    new_uuid,
    utcnow,
)

log = logging.getLogger("flowmind.execution_plane")

# Статусы Execution (канонические + совместимость со старым "success")
STATUS_PENDING = "pending"
STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_WAITING = "waiting"
STATUS_PAUSED = "paused"
STATUS_COMPLETED = "completed"
STATUS_SUCCESS = "success"  # legacy alias
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
STATUS_COMPENSATING = "compensating"
STATUS_PARTIALLY_COMPLETED = "partially_completed"

# Статусы NodeExecution
NODE_PENDING = "pending"
NODE_READY = "ready"
NODE_RUNNING = "running"
NODE_WAITING = "waiting"
NODE_COMPLETED = "completed"
NODE_FAILED = "failed"
NODE_SKIPPED = "skipped"
NODE_CANCELLED = "cancelled"


def compute_plan_hash(nodes: list, edges: list) -> str:
    payload = json.dumps({"nodes": nodes, "edges": edges}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


async def ensure_version_plan_hash(db: AsyncSession, version: WorkflowVersion) -> str:
    if version.plan_hash:
        return version.plan_hash
    version.plan_hash = compute_plan_hash(version.nodes or [], version.edges or [])
    await db.flush()
    return version.plan_hash


async def enqueue_outbox(
    db: AsyncSession,
    *,
    aggregate_type: str,
    aggregate_id: str,
    event_type: str,
    payload: Optional[dict] = None,
    delay_seconds: int = 0,
) -> OutboxEvent:
    event = OutboxEvent(
        id=new_uuid(),
        aggregate_type=aggregate_type,
        aggregate_id=str(aggregate_id),
        event_type=event_type,
        payload=payload or {},
        status="pending",
        available_at=utcnow() + timedelta(seconds=delay_seconds) if delay_seconds else utcnow(),
    )
    db.add(event)
    await db.flush()
    return event


async def start_node_execution(
    db: AsyncSession,
    execution: Execution,
    node_id: str,
    *,
    input_data: Any = None,
    iteration_path: str = "",
    branch_id: Optional[str] = None,
) -> tuple[NodeExecution, NodeExecutionAttempt]:
    """Создаёт NodeExecution + первую Attempt и возвращает их."""
    node_exec = NodeExecution(
        id=new_uuid(),
        execution_id=execution.id,
        node_id=node_id,
        iteration_path=iteration_path or "",
        branch_id=branch_id,
        status=NODE_RUNNING,
        input_data=_safe_json(input_data),
        attempt_count=1,
        started_at=utcnow(),
    )
    db.add(node_exec)
    await db.flush()

    attempt = NodeExecutionAttempt(
        id=new_uuid(),
        node_execution_id=node_exec.id,
        attempt_number=1,
        status="running",
        input_data=_safe_json(input_data),
        started_at=utcnow(),
    )
    db.add(attempt)
    await db.flush()
    return node_exec, attempt


async def complete_node_execution(
    db: AsyncSession,
    node_exec: NodeExecution,
    attempt: NodeExecutionAttempt,
    *,
    output_data: Any = None,
    error: Optional[str] = None,
    error_code: Optional[str] = None,
) -> None:
    now = utcnow()
    duration = None
    if attempt.started_at:
        duration = int((now - attempt.started_at).total_seconds() * 1000)

    if error:
        attempt.status = "failed"
        attempt.error_code = error_code or "NODE_ERROR"
        attempt.error_details = {"message": str(error)[:2000]}
        node_exec.status = NODE_FAILED
        node_exec.error_code = attempt.error_code
        node_exec.error_details = attempt.error_details
    else:
        attempt.status = "completed"
        attempt.output_data = _safe_json(output_data)
        node_exec.status = NODE_COMPLETED
        node_exec.output_data = attempt.output_data

    attempt.finished_at = now
    attempt.duration_ms = duration
    node_exec.finished_at = now
    node_exec.duration_ms = duration
    await db.flush()


async def retry_node_execution(
    db: AsyncSession,
    node_exec: NodeExecution,
    *,
    input_data: Any = None,
    max_attempts: int = 3,
) -> Optional[NodeExecutionAttempt]:
    """Создаёт новую Attempt, если не исчерпан лимит. Возвращает None, если retry запрещён."""
    if node_exec.attempt_count >= max_attempts:
        return None
    node_exec.attempt_count += 1
    node_exec.status = NODE_RUNNING
    node_exec.error_code = None
    node_exec.error_details = None
    node_exec.started_at = utcnow()
    node_exec.finished_at = None

    attempt = NodeExecutionAttempt(
        id=new_uuid(),
        node_execution_id=node_exec.id,
        attempt_number=node_exec.attempt_count,
        status="running",
        input_data=_safe_json(input_data),
        started_at=utcnow(),
    )
    db.add(attempt)
    await db.flush()
    return attempt


def default_retry_policy(node_config: dict) -> dict:
    """Читает retry_policy из config узла или возвращает значения по умолчанию."""
    policy = (node_config or {}).get("retry_policy") or {}
    return {
        "max_attempts": int(policy.get("max_attempts", 1)),
        "backoff_seconds": int(policy.get("backoff_seconds", 2)),
        "retry_on": policy.get("retry_on") or ["timeout", "rate_limit", "remote_unavailable"],
    }


async def save_checkpoint(
    db: AsyncSession,
    execution: Execution,
    *,
    label: str = "auto",
    context_snapshot: Optional[dict] = None,
) -> OutboxEvent:
    """Фиксирует checkpoint через outbox (и метаданные в result/logs при необходимости)."""
    payload = {
        "execution_id": execution.id,
        "label": label,
        "status": execution.status,
        "context": context_snapshot or {},
        "at": utcnow().isoformat(),
    }
    return await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(execution.id),
        event_type="checkpoint",
        payload=payload,
    )


async def mark_execution_waiting(
    db: AsyncSession,
    execution: Execution,
    *,
    reason: str = "wait",
    resume_token: Optional[str] = None,
    context_snapshot: Optional[dict] = None,
) -> None:
    """Переводит Execution в Waiting и освобождает вычислительный ресурс (Worker не держит процесс)."""
    execution.status = STATUS_WAITING
    await save_checkpoint(db, execution, label=f"waiting:{reason}", context_snapshot={
        **(context_snapshot or {}),
        "resume_token": resume_token,
        "reason": reason,
    })
    await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(execution.id),
        event_type="execution.waiting",
        payload={"reason": reason, "resume_token": resume_token},
    )
    await db.flush()


async def publish_pending_outbox(db: AsyncSession, limit: int = 50) -> int:
    """Простой dispatcher: помечает pending-события как published (заготовка для брокера)."""
    result = await db.execute(
        select(OutboxEvent)
        .where(OutboxEvent.status == "pending", OutboxEvent.available_at <= utcnow())
        .order_by(OutboxEvent.available_at)
        .limit(limit)
    )
    events = result.scalars().all()
    count = 0
    for event in events:
        # На Этапе 2 — только фиксация; реальная доставка в брокер — позже
        event.status = "published"
        event.published_at = utcnow()
        event.attempts += 1
        count += 1
        log.debug("Outbox published: %s %s", event.event_type, event.aggregate_id)
    if count:
        await db.flush()
    return count




# ── Idempotency & DLQ ──────────────────────────────────────────

async def claim_idempotency(
    db: AsyncSession,
    *,
    scope: str,
    key: str,
    payload_hash: Optional[str] = None,
    ttl_hours: int = 24,
) -> tuple[bool, Optional[dict]]:
    """Пытается занять idempotency key.
    Returns (is_new, previous_result_or_None).
    Если ключ уже есть — возвращает (False, stored payload).
    Хранение через OutboxEvent с aggregate_type='idempotency' (без отдельной таблицы на Этапе 2).
    """
    existing = (
        await db.execute(
            select(OutboxEvent).where(
                OutboxEvent.aggregate_type == "idempotency",
                OutboxEvent.aggregate_id == f"{scope}:{key}",
            ).limit(1)
        )
    ).scalar_one_or_none()
    if existing:
        return False, existing.payload
    event = OutboxEvent(
        id=new_uuid(),
        aggregate_type="idempotency",
        aggregate_id=f"{scope}:{key}",
        event_type="idempotency.claimed",
        payload={"key": key, "scope": scope, "payload_hash": payload_hash, "result": None},
        status="published",
        published_at=utcnow(),
        available_at=utcnow() + timedelta(hours=ttl_hours),
    )
    db.add(event)
    await db.flush()
    return True, None


async def store_idempotency_result(
    db: AsyncSession,
    *,
    scope: str,
    key: str,
    result: Any,
) -> None:
    row = (
        await db.execute(
            select(OutboxEvent).where(
                OutboxEvent.aggregate_type == "idempotency",
                OutboxEvent.aggregate_id == f"{scope}:{key}",
            ).limit(1)
        )
    ).scalar_one_or_none()
    if row:
        payload = dict(row.payload or {})
        payload["result"] = _safe_json(result)
        row.payload = payload
        await db.flush()


async def send_to_dlq(
    db: AsyncSession,
    *,
    aggregate_type: str,
    aggregate_id: str,
    reason: str,
    payload: Optional[dict] = None,
) -> OutboxEvent:
    """Dead-letter: событие, которое не удалось обработать автоматически."""
    return await enqueue_outbox(
        db,
        aggregate_type="dlq",
        aggregate_id=f"{aggregate_type}:{aggregate_id}",
        event_type="dlq.entry",
        payload={
            "original_type": aggregate_type,
            "original_id": str(aggregate_id),
            "reason": reason,
            "payload": payload or {},
            "at": utcnow().isoformat(),
        },
    )


async def list_dlq(db: AsyncSession, limit: int = 50) -> list:
    result = await db.execute(
        select(OutboxEvent)
        .where(OutboxEvent.aggregate_type == "dlq", OutboxEvent.status == "pending")
        .order_by(OutboxEvent.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


def make_idempotency_key(*parts: str) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def _safe_json(value: Any) -> Any:
    """Делает значение JSON-сериализуемым для записи в JSON-колонки."""
    if value is None:
        return None
    try:
        json.dumps(value, default=str)
        return value
    except (TypeError, ValueError):
        return {"_repr": str(value)[:4000]}
