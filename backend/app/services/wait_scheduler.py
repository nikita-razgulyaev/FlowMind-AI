"""Авто-resume Execution из Waiting по resume_at / seconds (Stage 3).

Ищет executions в status=waiting, у которых в result.waiting.seconds
или result.waiting.resume_at уже наступило время.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Execution, Workflow, User, utcnow
from .execution_plane import STATUS_WAITING
from .orchestrator import resume_execution

log = logging.getLogger("flowmind.wait_scheduler")


def _parse_resume_at(waiting: dict) -> Optional[datetime]:
    if not isinstance(waiting, dict):
        return None
    raw = waiting.get("resume_at")
    if isinstance(raw, str):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            pass
    seconds = waiting.get("seconds")
    started = waiting.get("started_at") or waiting.get("from")
    try:
        sec = float(seconds or 0)
    except (TypeError, ValueError):
        sec = 0
    if sec <= 0:
        return None
    if isinstance(started, str):
        try:
            base = datetime.fromisoformat(started.replace("Z", "+00:00"))
            if base.tzinfo is None:
                base = base.replace(tzinfo=timezone.utc)
            return base + timedelta(seconds=sec)
        except ValueError:
            pass
    # fallback: use finished/waiting marker not available — use created from execution outside
    return None


async def resume_due_waiting(db: AsyncSession, limit: int = 50) -> int:
    """Находит waiting executions с наступившим deadline и возобновляет их."""
    from .runner import start_in_background

    rows = (
        await db.execute(
            select(Execution)
            .where(Execution.status.in_([STATUS_WAITING, "waiting", "Waiting"]))
            .order_by(Execution.started_at.asc())
            .limit(limit * 3)
        )
    ).scalars().all()

    now = utcnow()
    resumed = 0
    for execution in rows:
        if resumed >= limit:
            break
        result = execution.result if isinstance(execution.result, dict) else {}
        waiting = result.get("waiting") or result.get("_flowmind_wait") or {}
        deadline = _parse_resume_at(waiting)
        if deadline is None and isinstance(waiting, dict):
            # resume_at was set at wait time as "now" — recompute from execution started + seconds
            try:
                sec = float(waiting.get("seconds") or 0)
            except (TypeError, ValueError):
                sec = 0
            if sec > 0 and execution.started_at:
                deadline = execution.started_at + timedelta(seconds=sec)
        if deadline is None or deadline > now:
            continue

        wf = await db.get(Workflow, execution.workflow_id)
        if not wf:
            continue
        user = await db.get(User, execution.user_id) if execution.user_id else None
        try:
            await resume_execution(db, execution)
            await db.commit()
            start_in_background(
                execution.id,
                execution.user_id or 0,
                wf.id,
                execution.trigger_data or {},
            )
            resumed += 1
            log.info("Auto-resumed waiting execution %s", execution.id)
        except Exception:
            log.exception("Failed to auto-resume execution %s", execution.id)
            await db.rollback()
    return resumed
