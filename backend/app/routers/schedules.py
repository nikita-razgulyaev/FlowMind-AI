"""Durable workflow schedules API."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import User, Workflow, WorkflowSchedule, new_uuid, utcnow

router = APIRouter(tags=["schedules"])


class ScheduleIn(BaseModel):
    workflow_id: int
    cron: Optional[str] = None
    interval_seconds: Optional[int] = Field(default=None, ge=60, le=86400 * 30)
    timezone: str = "UTC"
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    next_run_at: Optional[str] = None  # ISO; default now+interval


@router.get("/schedules")
async def list_schedules(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(WorkflowSchedule).where(WorkflowSchedule.user_id == user.id).order_by(WorkflowSchedule.created_at.desc())
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "workflow_id": r.workflow_id,
                "cron": r.cron,
                "interval_seconds": r.interval_seconds,
                "timezone": r.timezone,
                "enabled": r.enabled,
                "next_run_at": r.next_run_at,
                "last_run_at": r.last_run_at,
                "config": r.config or {},
            }
            for r in rows
        ]
    }


@router.post("/schedules")
async def create_schedule(data: ScheduleIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf = await db.get(Workflow, data.workflow_id)
    if not wf or wf.user_id != user.id:
        raise HTTPException(404, "Workflow not found")
    if not data.cron and not data.interval_seconds:
        raise HTTPException(400, "cron or interval_seconds required")
    now = utcnow()
    next_run = now + timedelta(seconds=data.interval_seconds or 3600)
    row = WorkflowSchedule(
        id=new_uuid(),
        workflow_id=data.workflow_id,
        user_id=user.id,
        cron=data.cron,
        interval_seconds=data.interval_seconds,
        timezone=data.timezone or "UTC",
        enabled=data.enabled,
        next_run_at=next_run,
        config=data.config or {},
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return {"id": row.id, "next_run_at": row.next_run_at}


@router.delete("/schedules/{schedule_id}")
async def delete_schedule(schedule_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    row = await db.get(WorkflowSchedule, schedule_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Not found")
    await db.delete(row)
    await db.commit()
    return {"ok": True}
