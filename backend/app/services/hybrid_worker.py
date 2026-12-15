"""Hybrid Worker skeleton (Stage 6 prep).

Отдельный процесс:
1) читает transactional outbox (event_type=execution.queued, status=pending);
2) claim → running;
3) execute_execution в своей DB-сессии;
4) помечает outbox published / failed.

API при settings.hybrid_worker_enabled не держит asyncio task на весь граф,
а только enqueue_outbox(execution.queued).
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import traceback
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..database import async_session
from ..models import Execution, OutboxEvent, User, Workflow, utcnow
from .execution_plane import STATUS_QUEUED, STATUS_RUNNING, enqueue_outbox

log = logging.getLogger("flowmind.hybrid_worker")

EVENT_QUEUED = "execution.queued"
EVENT_CLAIMED = "execution.claimed"
LEASE_SECONDS = 120  # processing без heartbeat → снова available


def worker_identity() -> str:
    return (
        settings.hybrid_worker_id
        or os.environ.get("HOSTNAME")
        or socket.gethostname()
        or "worker"
    )


async def enqueue_execution_job(
    db: AsyncSession,
    execution: Execution,
    *,
    user_id: int,
    workflow_id: int,
    trigger_data: Optional[dict] = None,
) -> OutboxEvent:
    """Ставит execution в очередь вместо in-process background task."""
    execution.status = STATUS_QUEUED
    event = await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(execution.id),
        event_type=EVENT_QUEUED,
        payload={
            "execution_id": execution.id,
            "user_id": user_id,
            "workflow_id": workflow_id,
            "trigger_data": trigger_data or execution.trigger_data or {},
            "enqueued_at": utcnow().isoformat(),
        },
    )
    await db.flush()
    return event


async def reclaim_stale_leases(db: AsyncSession) -> int:
    """processing с просроченным lease_until → снова pending."""
    from datetime import datetime, timezone
    now = utcnow()
    rows = (
        await db.execute(
            select(OutboxEvent).where(
                OutboxEvent.aggregate_type == "execution",
                OutboxEvent.event_type == EVENT_QUEUED,
                OutboxEvent.status == "processing",
            )
        )
    ).scalars().all()
    n = 0
    for ev in rows:
        payload = dict(ev.payload or {})
        lease = payload.get("lease_until")
        if not lease:
            continue
        try:
            # ISO from utcnow().isoformat()
            if isinstance(lease, str):
                end = datetime.fromisoformat(lease.replace("Z", "+00:00"))
            else:
                continue
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            if end <= now.replace(tzinfo=end.tzinfo) if now.tzinfo is None else (end <= now):
                ev.status = "pending"
                payload.pop("claimed_by", None)
                payload.pop("lease_until", None)
                payload["reclaimed_at"] = now.isoformat()
                ev.payload = payload
                n += 1
        except Exception:
            continue
    if n:
        await db.flush()
    return n


async def claim_queued_events(db: AsyncSession, *, limit: int = 10) -> list[OutboxEvent]:
    """Claim pending execution.queued.

    PostgreSQL: SELECT … FOR UPDATE SKIP LOCKED.
    SQLite/прочие: обычный SELECT + status transition.
    Lease: payload.lease_until = now + LEASE_SECONDS.
    """
    from datetime import timedelta
    from sqlalchemy import text as sa_text

    await reclaim_stale_leases(db)
    wid = worker_identity()
    lease_until = (utcnow() + timedelta(seconds=LEASE_SECONDS)).isoformat()
    claimed: list[OutboxEvent] = []

    dialect = db.bind.dialect.name if db.bind is not None else ""
    # async session: get dialect via connection
    try:
        conn = await db.connection()
        dialect = conn.dialect.name
    except Exception:
        dialect = ""

    if dialect == "postgresql":
        # SKIP LOCKED — два worker не возьмут одну строку
        result = await db.execute(
            sa_text(
                """
                SELECT id FROM outbox_events
                WHERE aggregate_type = 'execution'
                  AND event_type = :etype
                  AND status = 'pending'
                  AND available_at <= :now
                ORDER BY available_at ASC
                LIMIT :lim
                FOR UPDATE SKIP LOCKED
                """
            ),
            {"etype": EVENT_QUEUED, "now": utcnow(), "lim": limit},
        )
        ids = [r[0] for r in result.fetchall()]
        for eid in ids:
            ev = await db.get(OutboxEvent, eid)
            if not ev or ev.status != "pending":
                continue
            ev.status = "processing"
            ev.attempts = (ev.attempts or 0) + 1
            payload = dict(ev.payload or {})
            payload["claimed_by"] = wid
            payload["claimed_at"] = utcnow().isoformat()
            payload["lease_until"] = lease_until
            ev.payload = payload
            claimed.append(ev)
    else:
        rows = (
            await db.execute(
                select(OutboxEvent)
                .where(
                    OutboxEvent.aggregate_type == "execution",
                    OutboxEvent.event_type == EVENT_QUEUED,
                    OutboxEvent.status == "pending",
                    OutboxEvent.available_at <= utcnow(),
                )
                .order_by(OutboxEvent.available_at.asc())
                .limit(limit)
            )
        ).scalars().all()
        for ev in rows:
            if ev.status != "pending":
                continue
            ev.status = "processing"
            ev.attempts = (ev.attempts or 0) + 1
            payload = dict(ev.payload or {})
            payload["claimed_by"] = wid
            payload["claimed_at"] = utcnow().isoformat()
            payload["lease_until"] = lease_until
            ev.payload = payload
            claimed.append(ev)

    if claimed:
        await db.flush()
    return claimed


async def process_event(db: AsyncSession, event: OutboxEvent) -> bool:
    """Выполняет один queued execution. True = success."""
    from .runner import execute_execution

    payload = event.payload or {}
    execution_id = payload.get("execution_id") or (
        int(event.aggregate_id) if str(event.aggregate_id).isdigit() else None
    )
    user_id = payload.get("user_id")
    workflow_id = payload.get("workflow_id")
    trigger_data = payload.get("trigger_data") or {}

    if not execution_id:
        event.status = "failed"
        event.last_error = "missing execution_id"
        return False

    execution = await db.get(Execution, int(execution_id))
    if not execution:
        event.status = "failed"
        event.last_error = f"execution {execution_id} not found"
        return False

    # уже завершён — ack
    if execution.status in ("success", "completed", "failed", "cancelled", "compensating"):
        event.status = "published"
        event.published_at = utcnow()
        return True

    workflow = await db.get(Workflow, int(workflow_id or execution.workflow_id))
    user = await db.get(User, int(user_id or execution.user_id or 0))
    if not workflow or not user:
        event.status = "failed"
        event.last_error = "workflow or user missing"
        execution.status = "failed"
        execution.result = {"error": "Hybrid worker: workflow/user missing"}
        execution.finished_at = utcnow()
        return False

    execution.status = STATUS_RUNNING
    execution.worker_id = worker_identity()
    execution.heartbeat_at = utcnow()
    await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(execution.id),
        event_type=EVENT_CLAIMED,
        payload={"worker_id": worker_identity()},
    )
    await db.commit()

    try:
        async with async_session() as run_db:
            execution = await run_db.get(Execution, int(execution_id))
            workflow = await run_db.get(Workflow, workflow.id)
            user = await run_db.get(User, user.id)
            await execute_execution(run_db, user, workflow, execution, trigger_data)
        event.status = "published"
        event.published_at = utcnow()
        event.last_error = None
        return True
    except Exception as exc:
        log.exception("hybrid worker failed execution %s", execution_id)
        event.status = "failed"
        event.last_error = str(exc)[:2000]
        try:
            async with async_session() as fail_db:
                ex = await fail_db.get(Execution, int(execution_id))
                if ex and ex.status not in ("success", "completed", "failed"):
                    ex.status = "failed"
                    ex.result = {"error": f"Hybrid worker error: {exc}"}
                    ex.finished_at = utcnow()
                    await fail_db.commit()
        except Exception:
            traceback.print_exc()
        return False




STUCK_SECONDS = 180  # running без heartbeat дольше → requeue


async def beat(db: AsyncSession) -> None:
    """Пишет heartbeat worker в worker_heartbeats."""
    from ..models import WorkerHeartbeat
    wid = worker_identity()
    row = await db.get(WorkerHeartbeat, wid)
    if not row:
        row = WorkerHeartbeat(worker_id=wid, last_seen_at=utcnow(), meta={})
        db.add(row)
    else:
        row.last_seen_at = utcnow()
    await db.flush()


async def recover_stuck_executions(db: AsyncSession) -> int:
    """running с протухшим heartbeat_at → failed или re-queue."""
    from datetime import timedelta
    from ..models import Execution
    cutoff = utcnow() - timedelta(seconds=STUCK_SECONDS)
    rows = (
        await db.execute(
            select(Execution).where(
                Execution.status == STATUS_RUNNING,
                Execution.heartbeat_at.is_not(None),
                Execution.heartbeat_at < cutoff,
            ).limit(50)
        )
    ).scalars().all()
    n = 0
    for ex in rows:
        # re-queue for another worker attempt
        ex.status = STATUS_QUEUED
        ex.worker_id = None
        ex.heartbeat_at = None
        await enqueue_outbox(
            db,
            aggregate_type="execution",
            aggregate_id=str(ex.id),
            event_type=EVENT_QUEUED,
            payload={
                "execution_id": ex.id,
                "user_id": ex.user_id,
                "workflow_id": ex.workflow_id,
                "trigger_data": ex.trigger_data or {},
                "recovered": True,
            },
        )
        n += 1
    if n:
        await db.flush()
        log.warning("recovered %s stuck executions", n)
    return n


async def tick_schedules(db: AsyncSession) -> int:
    """Запускает due workflow_schedules."""
    from ..models import WorkflowSchedule, Workflow, User
    from .runner import create_execution
    now = utcnow()
    rows = (
        await db.execute(
            select(WorkflowSchedule).where(
                WorkflowSchedule.enabled.is_(True),
                WorkflowSchedule.next_run_at.is_not(None),
                WorkflowSchedule.next_run_at <= now,
            ).limit(20)
        )
    ).scalars().all()
    launched = 0
    for sch in rows:
        wf = await db.get(Workflow, sch.workflow_id)
        user = await db.get(User, sch.user_id)
        if not wf or not user or not wf.is_active:
            # push next_run to avoid hot loop
            from datetime import timedelta
            sch.next_run_at = now + timedelta(minutes=5)
            continue
        trigger = dict(sch.config or {})
        trigger.setdefault("input", f"schedule:{sch.id}")
        try:
            execution = await create_execution(db, user, wf, trigger, source="schedule")
            sch.last_run_at = now
            sch.last_execution_id = execution.id
            # next run
            from datetime import timedelta
            if sch.interval_seconds:
                sch.next_run_at = now + timedelta(seconds=max(60, int(sch.interval_seconds)))
            else:
                sch.next_run_at = now + timedelta(hours=1)  # cron parse later; default 1h
            await enqueue_execution_job(
                db, execution, user_id=user.id, workflow_id=wf.id, trigger_data=trigger
            )
            launched += 1
        except Exception:
            log.exception("schedule %s failed", sch.id)
            from datetime import timedelta
            sch.next_run_at = now + timedelta(minutes=10)
    if launched:
        await db.flush()
    return launched

async def worker_loop(stop_event: Optional[asyncio.Event] = None) -> None:
    """Главный цикл hybrid worker."""
    wid = worker_identity()
    log.info("Hybrid worker started id=%s poll=%.1fs", wid, settings.hybrid_worker_poll_seconds)
    while True:
        if stop_event and stop_event.is_set():
            break
        try:
            async with async_session() as db:
                await beat(db)
                await recover_stuck_executions(db)
                await tick_schedules(db)
                events = await claim_queued_events(db, limit=settings.hybrid_worker_batch_size)
                await db.commit()
            for ev in events:
                async with async_session() as db:
                    # reload
                    row = await db.get(OutboxEvent, ev.id)
                    if not row or row.status not in ("processing", "pending"):
                        continue
                    ok = await process_event(db, row)
                    await db.commit()
                    log.info(
                        "event %s execution=%s %s",
                        row.id,
                        (row.payload or {}).get("execution_id"),
                        "ok" if ok else "fail",
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("hybrid worker loop error")
        await asyncio.sleep(max(0.5, float(settings.hybrid_worker_poll_seconds)))


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [hybrid_worker] %(message)s",
    )
    asyncio.run(worker_loop())


if __name__ == "__main__":
    main()
