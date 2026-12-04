"""Database engine + session factory, wrapped in one object.

One `Database` per process (API, each MCP server, each worker). Everything else receives sessions from it,
so swapping MySQL → Cloud SQL (or a test database) is a settings change, not a code change.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from daleel.core.config import DatabaseSettings
from daleel.core.errors import DependencyUnavailable
from daleel.core.logging import get_logger

log = get_logger(__name__)


class Database:
    def __init__(self, settings: DatabaseSettings, *, url: str | None = None) -> None:
        self._engine: AsyncEngine = create_async_engine(
            url or settings.url,
            pool_size=settings.pool_size,
            max_overflow=settings.max_overflow,
            pool_pre_ping=True,          # drop dead connections (MySQL closes idle ones after wait_timeout)
            pool_recycle=1800,
            echo=settings.echo,
        )
        self._sessions = async_sessionmaker(
            self._engine,
            expire_on_commit=False,      # objects stay readable after commit (we return them to callers)
            autoflush=False,
        )

    @property
    def engine(self) -> AsyncEngine:
        return self._engine

    def new_session(self) -> AsyncSession:
        """A fresh session whose lifecycle the caller owns (used by UnitOfWork)."""
        return self._sessions()

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """A plain session. Prefer `UnitOfWork` for anything that writes."""
        async with self._sessions() as session:
            yield session

    async def ping(self) -> None:
        try:
            async with self._engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception as exc:
            log.error("database_unreachable", error=str(exc))
            raise DependencyUnavailable(detail=str(exc)) from exc

    async def dispose(self) -> None:
        await self._engine.dispose()
