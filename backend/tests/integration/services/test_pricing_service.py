"""PricingService against the real seeded data — including every pricing trap."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import update

from daleel.core.clock import FixedClock
from daleel.core.errors import NotFound
from daleel.db.models import PriceList
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import ApprovalStatus, UnitStatus
from daleel.domain.pricing import QuoteStatus
from daleel.services.pricing import PricingService

CAIRO = ZoneInfo("Africa/Cairo")


def service(db: Database, day: str = "2026-10-12") -> PricingService:
    return PricingService(db, FixedClock(datetime.fromisoformat(f"{day}T12:00").replace(tzinfo=CAIRO), CAIRO))


async def test_available_unit_gets_the_active_v2_price(seeded_db: Database) -> None:
    q = await service(seeded_db).quote("A-019")
    assert q.status is QuoteStatus.OK and q.quotable
    assert q.price_egp == 9_125_000
    assert q.source is not None and q.source.price_list_version == "v2"


async def test_code_is_normalised(seeded_db: Database) -> None:
    assert (await service(seeded_db).quote("  a-019 ")).price_egp == 9_125_000


async def test_sold_unit_is_never_priced(seeded_db: Database) -> None:
    q = await service(seeded_db).quote("E-508")
    assert q.status is QuoteStatus.UNIT_UNAVAILABLE and q.unit_status is UnitStatus.SOLD
    assert q.price_egp is None and q.source is None


async def test_unverified_addendum_blocks_the_price(seeded_db: Database) -> None:
    q = await service(seeded_db).quote("B-405")
    assert q.status is QuoteStatus.CONFLICTING_SOURCES
    assert q.price_egp is None                                    # neither 5,665,000 nor 5,950,000


async def test_addendum_not_yet_in_force_does_not_conflict(seeded_db: Database) -> None:
    q = await service(seeded_db, day="2026-08-01").quote("B-405")
    assert (q.status, q.price_egp) == (QuoteStatus.OK, 5_665_000)


async def test_approved_addendum_supersedes_the_base_list(seeded_db: Database) -> None:
    async with UnitOfWork(seeded_db) as uow:
        await uow.session.execute(update(PriceList).where(PriceList.version == "v2-addendum")
                                  .values(status=ApprovalStatus.ACTIVE))
        await uow.commit()
    q = await service(seeded_db).quote("B-405")
    assert (q.status, q.price_egp) == (QuoteStatus.OK, 5_950_000)
    assert q.source is not None and q.source.price_list_version == "v2-addendum"


async def test_rejected_addendum_lets_v2_through(seeded_db: Database) -> None:
    async with UnitOfWork(seeded_db) as uow:
        await uow.session.execute(update(PriceList).where(PriceList.version == "v2-addendum")
                                  .values(status=ApprovalStatus.REJECTED))
        await uow.commit()
    assert (await service(seeded_db).quote("B-405")).price_egp == 5_665_000


async def test_expired_v1_is_never_used_and_no_list_means_no_price(seeded_db: Database) -> None:
    q = await service(seeded_db, day="2027-01-05").quote("A-019")   # v2 ended 2026-12-31, v1 long expired
    assert (q.status, q.price_egp) == (QuoteStatus.NO_SOURCE, None)


async def test_unknown_unit_raises_not_found(seeded_db: Database) -> None:
    with pytest.raises(NotFound):
        await service(seeded_db).quote("Z-999")


async def test_payment_options_for_a_ready_unit(seeded_db: Database) -> None:
    opts = await service(seeded_db).payment_options("A-019")
    plans = {p.plan_code: p for p in opts.plans}
    assert set(plans) == {"PP-CASH", "PP-R3"}                     # P1 allows only these two
    cash, r3 = plans["PP-CASH"], plans["PP-R3"]
    assert (cash.discount_pct, cash.net_price_egp, cash.installment_egp) == (Decimal(5), 8_668_750, 0)
    assert (r3.down_payment_egp, r3.installments_count, r3.installment_egp) == (2_737_500, 12, 532_292)


async def test_no_payment_plans_without_a_quotable_price(seeded_db: Database) -> None:
    opts = await service(seeded_db).payment_options("B-405")
    assert opts.quote.status is QuoteStatus.CONFLICTING_SOURCES and opts.plans == ()


async def test_fees_compute_percentages_from_the_quoted_price(seeded_db: Database) -> None:
    fees = {f.code: f for f in (await service(seeded_db).fees("A-019")).fees}
    assert len(fees) == 6
    assert fees["maintenance_deposit"].amount_egp == 730_000      # 8% of 9,125,000
    assert fees["garage"].amount_egp == 350_000 and fees["garage"].optional


async def test_percentage_fees_stay_empty_when_price_is_blocked(seeded_db: Database) -> None:
    fees = {f.code: f for f in (await service(seeded_db).fees("B-405")).fees}
    assert fees["maintenance_deposit"].amount_egp is None
    assert fees["contract_admin"].amount_egp == 5_000              # fixed fees are still facts
