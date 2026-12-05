"""Integration fixtures: a REAL MySQL database named `<DB__NAME>_test`, created and wiped by the tests.

Credentials come from your backend/.env. Your real `daleel` database is never touched.
Run only these:      pytest -m integration
Skip them:           pytest -m "not integration"
"""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from daleel.core.config import BACKEND_DIR, DatabaseSettings, get_settings
from daleel.db.base import Base
from daleel.db.session import Database
from daleel.seed.catalog_seeder import CatalogSeeder
from daleel.seed.sources import MasterData

MASTER_DIR = BACKEND_DIR.parent / "data" / "master"


def _test_db_settings() -> DatabaseSettings:
    real = get_settings().db
    return real.model_copy(update={"name": f"{real.name}_test", "pool_size": 2, "max_overflow": 0})


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:                                   # everything under tests/integration is "integration"
        if "integration" in str(item.path):
            item.add_marker(pytest.mark.integration)


@pytest.fixture
def test_db_settings() -> DatabaseSettings:
    """Connection settings of the test database (for tests that need their own pool, e.g. concurrency)."""
    return _test_db_settings()


@pytest.fixture
async def test_db(test_db_settings: DatabaseSettings) -> AsyncIterator[Database]:
    settings = test_db_settings
    server_url = settings.url.replace(f"/{settings.name}?", "/?")          # connect without a database
    admin = create_async_engine(server_url)
    async with admin.begin() as conn:
        await conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{settings.name}` "
                                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"))
    await admin.dispose()

    db = Database(settings)
    try:
        yield db
    finally:
        await db.dispose()


# Tables the seeder fills (read-only for tests). Everything else is per-test data and is wiped before each test.
_SEEDED = frozenset({"project", "phase", "building", "unit_type", "unit", "unit_media", "price_list", "unit_price",
                     "payment_plan", "plan_phase_rule", "fee", "booking_terms"})


async def _is_seeded(db: Database) -> bool:
    """The seed is there AND the schema is today's (a batch that adds a table or a column rebuilds it once)."""
    try:
        async with db.session() as s:
            have = set((await s.execute(text("SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS "
                                             "WHERE TABLE_SCHEMA = DATABASE()"))).all())
            want = {(t.name, c.name) for t in Base.metadata.tables.values() for c in t.columns}
            if not want <= {(str(t), str(c)) for t, c in have}:
                return False
            return bool(await s.scalar(text("SELECT COUNT(*) FROM unit")) == 200)   # a unit added: seed again
    except Exception:                                    # tables missing (another test dropped the schema)
        return False


@pytest.fixture
async def seeded_db(test_db: Database) -> AsyncIterator[Database]:
    """The master data, loaded ONCE and reused; each test starts with no customers/bookings/tickets.

    Seeding takes seconds, wiping a few tables takes milliseconds — so we only rebuild when the schema is gone
    (e.g. after the migration or model tests dropped it) and otherwise just clean the per-test tables.
    """
    if not (MASTER_DIR / "units.csv").exists():
        pytest.skip("master data not present")
    data = MasterData.from_dir(MASTER_DIR)
    if not await _is_seeded(test_db):
        async with test_db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        await CatalogSeeder(test_db, data).run()
    async with test_db.engine.begin() as conn:
        await conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for name in Base.metadata.tables:
            if name not in _SEEDED:
                await conn.execute(text(f"TRUNCATE TABLE `{name}`"))
        await conn.execute(text("UPDATE price_list SET source_document_version_id = NULL"))   # docs were wiped
        for pl in data.facts.price_lists:                # undo tests that approve / reject a price list
            await conn.execute(text("UPDATE price_list SET status = :s WHERE version = :v"),
                               {"s": pl.approval_status.value, "v": pl.version})
        # undo the dashboard's changes: price versions it made, statuses it changed (batches S4/S5)
        versions = ", ".join(f"'{pl.version}'" for pl in data.facts.price_lists)
        await conn.execute(text(f"DELETE up FROM unit_price up JOIN price_list pl ON up.price_list_id = pl.id "
                                f"WHERE pl.version NOT IN ({versions})"))
        await conn.execute(text(f"DELETE FROM price_list WHERE version NOT IN ({versions})"))
        await conn.execute(text("UPDATE unit_price SET valid_from = NULL, valid_until = NULL"))
        for status in {u.status for u in data.units}:
            same = ", ".join(f"'{u.unit_id}'" for u in data.units if u.status is status)
            await conn.execute(text(f"UPDATE unit SET status = :s, listed_at = COALESCE(listed_at, UTC_TIMESTAMP()) "
                                    f"WHERE code IN ({same})"), {"s": status.value})
        await conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))      # the pooled connection goes back with checks ON
    yield test_db
