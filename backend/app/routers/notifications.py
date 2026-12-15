"""Уведомления пользователя (колокольчик в интерфейсе)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..deps import get_current_user
from ..models import Notification, User, utcnow

router = APIRouter()


def _dto(n: Notification) -> dict:
    return {
        "id": n.id, "kind": n.kind, "title": n.title, "body": n.body or "", "link": n.link, "data": n.data or {},
        "read": n.read_at is not None, "created_at": n.created_at.isoformat() if n.created_at else None,
    }


async def _unread(db: AsyncSession, user_id: int) -> int:
    return (await db.execute(select(func.count()).select_from(Notification).where(Notification.user_id == user_id, Notification.read_at.is_(None)))).scalar() or 0


@router.get("/notifications")
async def list_notifications(unread_only: bool = False, limit: int = 30, before_id: Optional[int] = None,
                             user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    q = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    if before_id:
        q = q.where(Notification.id < before_id)
    rows = (await db.execute(q.order_by(Notification.id.desc()).limit(max(1, min(limit, 100))))).scalars().all()
    return {"items": [_dto(n) for n in rows], "unread": await _unread(db, user.id)}


@router.get("/notifications/unread-count")
async def unread_count(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return {"unread": await _unread(db, user.id)}


@router.post("/notifications/read-all")
async def read_all(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await db.execute(update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None)).values(read_at=utcnow()))
    await db.commit()
    return {"unread": 0}


@router.post("/notifications/{notification_id}/read")
async def mark_read(notification_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    n = await db.get(Notification, notification_id)
    if not n or n.user_id != user.id:
        raise HTTPException(404, "Уведомление не найдено")
    if n.read_at is None:
        n.read_at = utcnow()
        await db.commit()
    return {"unread": await _unread(db, user.id)}
