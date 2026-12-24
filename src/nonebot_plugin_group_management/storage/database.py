from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

import nonebot_plugin_localstore as localstore
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from .models import Base
from ..config import get_config


def resolve_default_db_url() -> str:
    cfg = get_config()
    if cfg.gm_db_url:
        return cfg.gm_db_url
    data_dir = localstore.get_plugin_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "group_management.db"
    return f"sqlite+aiosqlite:///{db_path.as_posix()}"


class DatabaseManager:
    """SQLAlchemy 2.0 异步数据库管理器"""

    def __init__(self, db_url: str | None = None) -> None:
        self.db_url = db_url or resolve_default_db_url()
        self.is_sqlite = self.db_url.startswith("sqlite")
        self.is_memory = ":memory:" in self.db_url
        self.engine: AsyncEngine = create_async_engine(
            self.db_url,
            future=True,
            pool_pre_ping=not self.is_sqlite,
        )
        if self.is_sqlite:
            self._configure_sqlite_pragmas()
        self.session_factory = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        self._initialized = False

    def _configure_sqlite_pragmas(self) -> None:
        is_memory = self.is_memory

        @event.listens_for(self.engine.sync_engine, "connect")
        def _set_pragma(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            if not is_memory:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    async def init_db(self) -> None:
        if self._initialized:
            return
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self._initialized = True

    async def close(self) -> None:
        await self.engine.dispose()
        self._initialized = False

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        if not self._initialized:
            await self.init_db()
        async with self.session_factory() as sess:
            yield sess


_db_instance: DatabaseManager | None = None


def get_db() -> DatabaseManager:
    global _db_instance
    if _db_instance is None:
        _db_instance = DatabaseManager()
    return _db_instance


def set_db(db: DatabaseManager | None) -> None:
    global _db_instance
    _db_instance = db
