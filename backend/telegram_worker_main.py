#!/usr/bin/env python3
"""Отдельный процесс Telegram long polling.

API при TELEGRAM_WORKER_EXTERNAL=true / telegram_worker_external не запускает poller.
Cloud с PUBLIC_BASE_URL → webhook (по умолчанию), этот процесс не нужен.

Запуск:
  TELEGRAM_MODE=polling TELEGRAM_WORKER_EXTERNAL=true python telegram_worker_main.py
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [telegram_worker] %(message)s",
)
log = logging.getLogger("telegram_worker")


async def amain() -> None:
    # force polling in this process regardless of cloud/local auto
    os.environ.setdefault("TELEGRAM_MODE", "polling")
    from app.config import settings
    from app.database import async_session
    from app.migrations import run_migrations
    from app.services.telegram_service import poller

    if settings.auto_migrate:
        try:
            await run_migrations()
        except Exception:
            log.exception("migrate failed (continuing)")

    log.info(
        "Telegram worker start mode=%s deployment=%s",
        settings.effective_telegram_mode,
        settings.deployment_mode,
    )
    # ensure mode is polling for this process
    if settings.effective_telegram_mode not in ("polling", "auto"):
        log.warning("effective mode is %s — starting poller anyway for worker process", settings.effective_telegram_mode)

    poller.start()
    stop = asyncio.Event()

    def _stop(*_):
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop)
        except NotImplementedError:
            pass

    await stop.wait()
    await poller.stop()
    log.info("Telegram worker stopped")


if __name__ == "__main__":
    asyncio.run(amain())
