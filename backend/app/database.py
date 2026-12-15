from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

import os

from sqlalchemy.pool import NullPool

from .config import normalize_database_url, settings

_url, _connect_args = normalize_database_url(settings.database_url)

# В тестах соединения не переиспользуются между event loop-ами (TestClient и asyncio.run в тестах), иначе asyncpg падает
_pool_kwargs = {"poolclass": NullPool} if os.environ.get("FLOWMIND_DB_NULLPOOL") == "1" else {"pool_pre_ping": True}
engine = create_async_engine(_url, echo=False, connect_args=_connect_args, **_pool_kwargs)


if str(_url).startswith("sqlite"):
    # SQLite по умолчанию игнорирует FOREIGN KEY и ON DELETE CASCADE: без этого удаление сценария оставляет версии-«сироты»
    @event.listens_for(engine.sync_engine, "connect")
    def _sqlite_enable_foreign_keys(dbapi_connection, _record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
Base = declarative_base()


async def get_db():
    async with async_session() as session:
        yield session
