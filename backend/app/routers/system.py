import hmac
import logging
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from ..config import settings
from ..database import async_session
from ..services.platform_ai import get_app_setting

log = logging.getLogger("flowmind.system")
router = APIRouter(tags=["system"])


@router.get("/health")
async def health():
    """Проверка живости процесса. БД проверяем мягко — 503, а не падение процесса."""
    try:
        async with async_session() as db:
            await db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as exc:
        log.exception("health: database unreachable: %s", exc)
        return JSONResponse({"status": "degraded", "detail": "database unavailable"}, status_code=503)


@router.get("/config")
async def public_config():
    """Публичные параметры развёртывания — по ним фронтенд решает, что показывать."""
    ai_enabled = True
    try:
        async with async_session() as db:
            ai_enabled = bool(await get_app_setting(db, "ai_enabled", True))
    except Exception as exc:
        log.warning("config: cannot read app settings (%s) — using defaults", exc)

    return {
        "deployment_mode": settings.deployment_mode.lower(),
        "auth_required": settings.auth_required,
        "payment_provider": settings.payment_provider,
        "demo_mode": settings.demo_mode,
        "require_email_verification": settings.require_email_verification,
        "default_llm_mode": settings.default_llm_mode,
        "ollama_model": settings.ollama_model,
        "platform_ai_available": settings.platform_llm_configured and ai_enabled,
        "telegram_mode": settings.effective_telegram_mode,
        "code_sandbox_allowed": settings.code_sandbox_allowed,
        "languages": ["ru"],
        "feedback_enabled": settings.feedback_on,
        "contacts": settings.contacts,
    }


@router.get("/metrics")
async def metrics(authorization: Optional[str] = Header(default=None)):
    """Очередь executions, outbox, heartbeats workers. Если METRICS_TOKEN задан — нужен Bearer."""
    token = (settings.metrics_token or "").strip()
    if not token and settings.is_cloud:
        # Метрики раскрывают нагрузку и состояние очереди: в облаке без токена они закрыты
        raise HTTPException(401, "metrics token required")
    if token:
        auth = authorization or ""
        if not (hmac.compare_digest(auth, f"Bearer {token}") or hmac.compare_digest(auth, token)):
            raise HTTPException(401, "metrics token required")

    from ..models import Execution, OutboxEvent, WorkerHeartbeat

    data = {
        "status": "ok",
        "code_sandbox_allowed": settings.code_sandbox_allowed,
        "hybrid_worker_enabled": settings.hybrid_worker_enabled,
        "telegram_mode": settings.effective_telegram_mode,
    }
    try:
        async with async_session() as db:
            queued = (
                await db.execute(select(func.count()).select_from(Execution).where(Execution.status == "queued"))
            ).scalar() or 0
            running = (
                await db.execute(select(func.count()).select_from(Execution).where(Execution.status == "running"))
            ).scalar() or 0
            pending_outbox = (
                await db.execute(
                    select(func.count())
                    .select_from(OutboxEvent)
                    .where(OutboxEvent.status == "pending", OutboxEvent.event_type == "execution.queued")
                )
            ).scalar() or 0
            workers = (await db.execute(select(WorkerHeartbeat))).scalars().all()
            data.update(
                {
                    "executions_queued": int(queued),
                    "executions_running": int(running),
                    "outbox_execution_queued": int(pending_outbox),
                    "workers": [
                        {
                            "worker_id": w.worker_id,
                            "last_seen_at": w.last_seen_at.isoformat() if w.last_seen_at else None,
                        }
                        for w in workers
                    ],
                }
            )
    except Exception as exc:
        log.warning("metrics degraded: %s", exc)
        data["status"] = "degraded"
        data["error"] = str(exc)[:200]
    return data
