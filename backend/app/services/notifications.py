"""Уведомления: запись в колокольчик и (по желанию пользователя) письмо.

Письма о запросах доступа ограничены: не чаще одного письма в 10 минут на владельца, чтобы публичный сценарий
не превратил почту в поток. В колокольчике при этом видны все запросы.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..models import Notification, User, utcnow
from .mailer import send_email

log = logging.getLogger("flowmind.notifications")

ACCESS_REQUEST = "access_request"
ACCESS_APPROVED = "access_approved"
ACCESS_DENIED = "access_denied"
ADDED_COLLABORATOR = "added_collaborator"

EMAIL_MIN_INTERVAL = timedelta(minutes=10)
KEEP_READ_DAYS = 60
KEEP_ALL_DAYS = 180


async def notify(db: AsyncSession, user_id: int, kind: str, title: str, body: str = "", link: Optional[str] = None,
                 data: Optional[dict[str, Any]] = None) -> Notification:
    """Добавляет уведомление. Фиксацию (commit) делает вызывающий, вместе со своими изменениями."""
    n = Notification(user_id=user_id, kind=kind, title=title[:200], body=(body or "")[:1000], link=link, data=data or {})
    db.add(n)
    await db.flush()
    return n


async def mark_request_resolved(db: AsyncSession, owner_id: int, workflow_id: int, request_id: int) -> None:
    """Запрос обработан (в окне доступа или прямо из колокольчика): его уведомление больше не «новое»."""
    rows = (
        await db.execute(
            select(Notification).where(Notification.user_id == owner_id, Notification.kind == ACCESS_REQUEST, Notification.read_at.is_(None))
        )
    ).scalars().all()
    for n in rows:
        d = n.data or {}
        if d.get("workflow_id") == workflow_id and d.get("request_id") == request_id:
            n.read_at = utcnow()


def _abs(link: Optional[str]) -> str:
    base = (settings.public_base_url or "").rstrip("/")
    return f"{base}{link}" if base and link else ""


async def email_about_request(db: AsyncSession, owner: User, notification: Notification) -> bool:
    """Письмо владельцу о новом запросе. Вызывать после commit. True — письмо отправлено (или записано в лог без SMTP)."""
    if (owner.settings or {}).get("notifyEmail") is False or not owner.email:
        return False
    since = utcnow() - EMAIL_MIN_INTERVAL
    recent = (
        await db.execute(
            select(func.count()).select_from(Notification).where(
                Notification.user_id == owner.id, Notification.kind == ACCESS_REQUEST, Notification.emailed_at > since
            )
        )
    ).scalar() or 0
    if recent:
        return False
    notification.emailed_at = utcnow()
    await db.commit()
    link = _abs(notification.link)
    lines = [
        "Здравствуйте!", "", notification.title + ".",
        *([notification.body] if notification.body else []),
        "", f"Разрешить или отклонить: {link}" if link else "Откройте FlowMind AI, чтобы ответить на запрос.",
        "", f"Отключить такие письма можно в настройках{': ' + _abs('/settings') if _abs('/settings') else ''}.",
    ]
    await send_email(owner.email, notification.title, "\n".join(lines))
    return True


async def cleanup_notifications(db: AsyncSession) -> int:
    now = utcnow()
    res1 = await db.execute(delete(Notification).where(Notification.read_at.is_not(None), Notification.read_at < now - timedelta(days=KEEP_READ_DAYS)))
    res2 = await db.execute(delete(Notification).where(Notification.created_at < now - timedelta(days=KEEP_ALL_DAYS)))
    await db.commit()
    return (res1.rowcount or 0) + (res2.rowcount or 0)
