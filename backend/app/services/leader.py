"""Выбор «главного» процесса для фоновых задач (продления подписок, расписания, проверка почты).

Если API запущен в нескольких экземплярах, каждая задача должна выполняться ровно одним из них, иначе подписки продлятся
дважды, а сценарии по расписанию запустятся несколько раз. В PostgreSQL для этого служит advisory-блокировка на отдельном
соединении: пока процесс жив, держит её он; упал — соединение закрылось, и блокировку подхватит другой.
В SQLite процесс всегда один, поэтому он всегда «главный».
"""
from __future__ import annotations

import logging

from sqlalchemy import text

from ..database import engine

log = logging.getLogger("flowmind.leader")


class LeaderLock:
    def __init__(self, key: int):
        self.key = key
        self._conn = None

    @property
    def enabled(self) -> bool:
        return engine.dialect.name == "postgresql"

    async def acquire(self) -> bool:
        """True, если этот процесс сейчас выполняет фоновые задачи. Вызывается на каждом шаге цикла."""
        if not self.enabled:
            return True
        if self._conn is not None:
            try:
                await self._conn.execute(text("SELECT 1"))
                return True
            except Exception:
                log.warning("Соединение с блокировкой лидера потеряно — пробую захватить заново")
                await self._drop()
        conn = await engine.connect()
        try:
            await conn.execution_options(isolation_level="AUTOCOMMIT")
            got = bool((await conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": self.key})).scalar())
        except Exception:
            await conn.close()
            raise
        if got:
            self._conn = conn
            log.info("Процесс стал главным для фоновых задач")
            return True
        await conn.close()
        return False

    async def release(self) -> None:
        await self._drop()

    async def _drop(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                await conn.close()
            except Exception:
                pass


background_leader = LeaderLock(key=7_310_001)
