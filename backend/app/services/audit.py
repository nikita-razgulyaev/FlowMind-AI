"""Аудит действий пользователей и системы (Stage 4).

Расширяет admin-only AuditLog: user_id, organization_id, action taxonomy.
Обратная совместимость с существующей таблицей audit_log.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import AuditLog, utcnow

log = logging.getLogger("flowmind.audit")


async def write_audit(
    db: AsyncSession,
    *,
    action: str,
    user_id: Optional[int] = None,
    user_email: str = "",
    target: str = "",
    details: Optional[dict] = None,
    organization_id: Optional[str] = None,
) -> AuditLog:
    """Пишет запись аудита. Не коммитит — caller управляет транзакцией."""
    payload = dict(details or {})
    if organization_id:
        payload.setdefault("organization_id", organization_id)
    if user_id is not None:
        payload.setdefault("user_id", user_id)
    row = AuditLog(
        admin_id=user_id,  # legacy column name
        admin_email=user_email or "",
        action=action,
        target=(target or "")[:120],
        details=payload,
        created_at=utcnow(),
    )
    db.add(row)
    try:
        await db.flush()
    except Exception:
        log.exception("audit write failed action=%s", action)
    return row


# Рекомендуемые action codes
ACTION_WORKFLOW_PUBLISH = "workflow.publish"
ACTION_WORKFLOW_EXPORT = "workflow.export"
ACTION_WORKFLOW_IMPORT = "workflow.import"
ACTION_EXECUTION_REPLAY = "execution.replay"
ACTION_EXECUTION_CANCEL = "execution.cancel"
ACTION_CONNECTION_CREATE = "connection.create"
ACTION_CONNECTION_DELETE = "connection.delete"
ACTION_VARIABLE_UPSERT = "variable.upsert"
ACTION_CODE_NODE_RUN = "code_node.run"  # optional high-volume — use sparingly
ACTION_SUBWORKFLOW_START = "subworkflow.start"
