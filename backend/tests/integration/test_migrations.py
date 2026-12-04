"""Migrations are the ONLY way the real schema is created — prove they match the models exactly."""
from __future__ import annotations

import asyncio

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import text

from daleel.core.config import BACKEND_DIR
from daleel.db.base import Base
from daleel.db.session import Database


def _alembic(db: Database) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["db_url"] = db.engine.url.render_as_string(hide_password=False)
    cfg.attributes["configure_logger"] = False
    return cfg


async def _tables(db: Database) -> set[str]:
    async with db.session() as s:
        return set((await s.execute(text(
            "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"))).scalars())


async def _reset(db: Database) -> None:
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))


async def test_upgrade_creates_exactly_the_model_schema(test_db: Database) -> None:
    await _reset(test_db)
    cfg = _alembic(test_db)
    await asyncio.to_thread(command.upgrade, cfg, "head")       # env.py runs its own event loop → thread

    assert await _tables(test_db) == set(Base.metadata.tables) | {"alembic_version"}

    async with test_db.engine.connect() as conn:
        diff = await conn.run_sync(lambda c: compare_metadata(MigrationContext.configure(c), Base.metadata))
    assert diff == [], f"models and migrations disagree: {diff}"


async def test_downgrade_removes_everything(test_db: Database) -> None:
    await _reset(test_db)
    cfg = _alembic(test_db)
    await asyncio.to_thread(command.upgrade, cfg, "head")
    await asyncio.to_thread(command.downgrade, cfg, "base")
    assert await _tables(test_db) == {"alembic_version"}
