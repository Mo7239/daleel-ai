"""Phase 1 / batch 1: the persistence foundation against a real MySQL."""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import ClassVar
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import ForeignKey, MetaData, String, UniqueConstraint, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from daleel.core.config import DatabaseSettings
from daleel.core.errors import DependencyUnavailable
from daleel.db.base import NAMING_CONVENTION, Timestamped, UUIDPrimaryKey
from daleel.db.session import Database
from daleel.db.types import UTCDateTime
from daleel.db.uow import UnitOfWork

CAIRO = ZoneInfo("Africa/Cairo")


# Test-only models on their OWN metadata (same conventions as the real Base) so they never leak into migrations.
class _TBase(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: ClassVar[dict[type, object]] = {datetime: UTCDateTime(), str: String(255)}


class _Owner(UUIDPrimaryKey, Timestamped, _TBase):
    __tablename__ = "t_owner"
    name: Mapped[str]
    email: Mapped[str] = mapped_column(unique=True)
    pets: Mapped[list[_Pet]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class _Pet(UUIDPrimaryKey, _TBase):
    __tablename__ = "t_pet"
    __table_args__ = (UniqueConstraint("owner_id", "name"),)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("t_owner.id", ondelete="CASCADE"))
    name: Mapped[str]
    adopted_at: Mapped[datetime]
    owner: Mapped[_Owner] = relationship(back_populates="pets")


@pytest.fixture
async def db(test_db: Database) -> AsyncIterator[Database]:
    async with test_db.engine.begin() as conn:
        await conn.run_sync(_TBase.metadata.drop_all)
        await conn.run_sync(_TBase.metadata.create_all)
    yield test_db
    async with test_db.engine.begin() as conn:
        await conn.run_sync(_TBase.metadata.drop_all)


async def test_arabic_text_roundtrip(db: Database) -> None:
    async with UnitOfWork(db) as uow:
        uow.session.add(_Owner(name="كريم عبد الرحمن", email="k@x.com"))
        await uow.commit()
    async with db.session() as s:
        assert (await s.scalar(select(_Owner.name))) == "كريم عبد الرحمن"


async def test_datetimes_roundtrip_as_utc(db: Database) -> None:
    cairo_time = datetime(2026, 10, 10, 12, 0, tzinfo=CAIRO)
    async with UnitOfWork(db) as uow:
        owner = _Owner(name="هبة", email="h@x.com", pets=[_Pet(name="مشمش", adopted_at=cairo_time)])
        uow.session.add(owner)
        await uow.commit()
    async with db.session() as s:
        adopted = await s.scalar(select(_Pet.adopted_at))
    assert adopted == cairo_time and adopted.tzinfo == UTC


async def test_timestamps_are_set_by_the_database(db: Database) -> None:
    async with UnitOfWork(db) as uow:
        uow.session.add(_Owner(name="حسن", email="hs@x.com"))
        await uow.commit()
    async with db.session() as s:
        created = await s.scalar(select(_Owner.created_at))
    assert created is not None and abs(datetime.now(UTC) - created) < timedelta(minutes=1)


async def test_uow_without_commit_saves_nothing(db: Database) -> None:
    async with UnitOfWork(db) as uow:
        uow.session.add(_Owner(name="سامح", email="s@x.com"))
        await uow.flush()                                   # SQL was sent… but never committed
    async with db.session() as s:
        assert (await s.scalar(select(_Owner.id))) is None


async def test_uow_rolls_back_on_exception(db: Database) -> None:
    with pytest.raises(RuntimeError):
        async with UnitOfWork(db) as uow:
            uow.session.add(_Owner(name="منى", email="m@x.com"))
            await uow.flush()
            raise RuntimeError("payment step failed")
    async with db.session() as s:
        assert (await s.scalar(select(_Owner.id))) is None


async def test_constraints_are_enforced_and_named(db: Database) -> None:
    async with UnitOfWork(db) as uow:
        uow.session.add(_Owner(name="أ", email="dup@x.com"))
        await uow.commit()
    with pytest.raises(IntegrityError):
        async with UnitOfWork(db) as uow:
            uow.session.add(_Owner(name="ب", email="dup@x.com"))
            await uow.commit()
    async with db.session() as s:
        names = set((await s.execute(text(
            "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN ('t_owner','t_pet')"))).scalars())
    assert {"uq_t_owner_email", "uq_t_pet_owner_id_name", "fk_t_pet_owner_id_t_owner"} <= names


async def test_concurrent_sessions_are_isolated(db: Database) -> None:
    async def add(i: int) -> None:
        async with UnitOfWork(db) as uow:
            uow.session.add(_Owner(name=f"عميل {i}", email=f"c{i}@x.com"))
            await uow.commit()

    await asyncio.gather(*(add(i) for i in range(5)))
    async with db.session() as s:
        assert len((await s.scalars(select(_Owner.id))).all()) == 5


async def test_ping_reports_unreachable_database() -> None:
    bad = Database(DatabaseSettings(port=1, pool_size=1, max_overflow=0))
    with pytest.raises(DependencyUnavailable):
        await bad.ping()
    await bad.dispose()
