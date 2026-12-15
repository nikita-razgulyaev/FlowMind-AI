#!/usr/bin/env python3
"""Проверка живости воркера для Docker: код 0, если он отмечался в worker_heartbeats за последние 90 секунд."""
import asyncio
import os
import sys
from datetime import timedelta

from sqlalchemy import select

from app.database import async_session
from app.models import WorkerHeartbeat, utcnow

MAX_AGE = timedelta(seconds=int(os.environ.get("WORKER_HEALTH_MAX_AGE", "90")))


async def main() -> int:
    worker_id = os.environ.get("HYBRID_WORKER_ID")
    async with async_session() as db:
        query = select(WorkerHeartbeat.last_seen_at)
        if worker_id:
            query = query.where(WorkerHeartbeat.worker_id == worker_id)
        seen = (await db.execute(query.order_by(WorkerHeartbeat.last_seen_at.desc()).limit(1))).scalar()
    return 0 if seen and utcnow() - seen <= MAX_AGE else 1


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except Exception:
        sys.exit(1)
