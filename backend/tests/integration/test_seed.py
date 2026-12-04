"""The seeded database must match the master facts exactly — including the intentional traps."""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import func, select

from daleel.core.config import BACKEND_DIR
from daleel.db.base import Base
from daleel.db.models import Fee, PlanPhaseRule, PriceList, Unit, UnitPrice
from daleel.db.session import Database
from daleel.domain.enums import ApprovalStatus, UnitStatus
from daleel.seed.catalog_seeder import CatalogSeeder
from daleel.seed.sources import MasterData

MASTER_DIR = BACKEND_DIR.parent / "data" / "master"
pytestmark = pytest.mark.skipif(not (MASTER_DIR / "units.csv").exists(), reason="master data not present")


@pytest.fixture
async def seeded(test_db: Database) -> AsyncIterator[tuple[Database, MasterData]]:
    async with test_db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    data = MasterData.from_dir(MASTER_DIR)
    report = await CatalogSeeder(test_db, data).run()
    assert not report.already_seeded
    yield test_db, data
    async with test_db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


async def _price(db: Database, unit_code: str, version: str) -> int | None:
    async with db.session() as s:
        return await s.scalar(select(UnitPrice.price_egp).join(Unit).join(PriceList)
                              .where(Unit.code == unit_code, PriceList.version == version))


async def test_counts_match_the_master_summary(seeded: tuple[Database, MasterData]) -> None:
    db, _ = seeded
    async with db.session() as s:
        by_status = dict((await s.execute(select(Unit.status, func.count()).group_by(Unit.status))).all())
        assert await s.scalar(select(func.count()).select_from(Unit)) == 200
        assert by_status == {UnitStatus.AVAILABLE: 100, UnitStatus.SOLD: 80, UnitStatus.RESERVED: 20}
        assert await s.scalar(select(func.count()).select_from(Fee)) == 6
        assert await s.scalar(select(func.count()).select_from(PlanPhaseRule)) == 9   # 3+1+2+2+1 phase rules


async def test_every_unit_price_equals_the_csv(seeded: tuple[Database, MasterData]) -> None:
    db, data = seeded
    async with db.session() as s:
        rows = (await s.execute(select(Unit.code, PriceList.version, UnitPrice.price_egp)
                                .join(UnitPrice, UnitPrice.unit_id == Unit.id).join(PriceList))).all()
    db_prices = {(code, version): price for code, version, price in rows}
    for u in data.units:
        assert db_prices[(u.unit_id, "v1")] == u.price_v1
        assert db_prices[(u.unit_id, "v2")] == u.price_v2


async def test_traps_are_present(seeded: tuple[Database, MasterData]) -> None:
    db, _ = seeded
    assert await _price(db, "A-019", "v2") == 9_125_000
    assert await _price(db, "B-405", "v2") == 5_665_000                 # active list
    assert await _price(db, "B-405", "v2-addendum") == 5_950_000        # conflicting, unverified addendum
    async with db.session() as s:
        statuses = dict((await s.execute(select(PriceList.version, PriceList.status))).all())
        stale = set(await s.scalars(select(Unit.status).where(Unit.code.in_(["E-508", "A-611", "D-104", "B-115"]))))
    assert statuses == {"v1": ApprovalStatus.EXPIRED, "v2": ApprovalStatus.ACTIVE,
                        "v2-addendum": ApprovalStatus.UNVERIFIED}
    assert stale == {UnitStatus.SOLD}                                    # old brochures say "available"


async def test_seeding_twice_changes_nothing(seeded: tuple[Database, MasterData]) -> None:
    db, data = seeded
    report = await CatalogSeeder(db, data).run()
    assert report.already_seeded
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(Unit)) == 200
