"""Unit of Work: one business operation = one transaction.

    async with UnitOfWork(db) as uow:
        ...                 # repositories use uow.session
        await uow.commit()  # explicit: nothing is saved unless the service says so

Leaving the block without commit (or with an exception) rolls everything back, so a booking can never be
half-written (slot taken but booking row missing). Repositories are attached here in Phase 2.
"""
from __future__ import annotations

from types import TracebackType
from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession

from daleel.db.session import Database


class UnitOfWork:
    def __init__(self, db: Database) -> None:
        self._db = db
        self._session: AsyncSession | None = None

    @property
    def session(self) -> AsyncSession:
        if self._session is None:
            raise RuntimeError("UnitOfWork used outside `async with`")
        return self._session

    async def __aenter__(self) -> Self:
        self._session = self._db.new_session()
        return self

    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                        tb: TracebackType | None) -> None:
        session = self.session
        try:
            await session.rollback()          # discards anything not committed (no-op after a commit)
        finally:
            await session.close()
            self._session = None

    async def commit(self) -> None:
        await self.session.commit()

    async def rollback(self) -> None:
        await self.session.rollback()

    async def flush(self) -> None:
        """Send pending SQL now (e.g. to get DB errors early) without committing."""
        await self.session.flush()
