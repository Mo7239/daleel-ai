"""Phase 1 / batch 2: the real schema — relations, constraints and enum storage against MySQL."""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import selectinload

from daleel.db.base import Base
from daleel.db.models import (
    Booking,
    Building,
    Customer,
    Fee,
    Lead,
    LeadPreference,
    Phase,
    PriceList,
    Project,
    Unit,
    UnitPrice,
    UnitType,
    ViewingSlot,
)
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import (
    ApprovalStatus,
    ConstructionStatus,
    Finishing,
    Governorate,
    PreferenceField,
    PreferenceStatus,
    PriceListKind,
    UnitStatus,
    UnitTypeCode,
    ViewType,
)

NOW = datetime(2026, 10, 12, 10, 0, tzinfo=UTC)
# A violated CHECK is IntegrityError on MySQL but OperationalError on MariaDB (error 4025) — accept both.
CHECK_FAILED = (IntegrityError, OperationalError)


@pytest.fixture
async def db(test_db: Database) -> AsyncIterator[Database]:
    async with test_db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield test_db
    async with test_db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


class Seed(NamedTuple):
    project: Project
    unit: Unit
    plist: PriceList
    building: Building


async def _seed_minimal(db: Database) -> Seed:
    """Project → phase → building → unit + an active price list with one price."""
    async with UnitOfWork(db) as uow:
        project = Project(code="DALEEL", name_ar="دليل", developer_ar="زاوولف", city_ar="القاهرة الجديدة",
                          district_ar="التجمع الخامس", total_area_feddan=Decimal("42"),
                          governorate=Governorate.CAIRO)
        phase = Phase(project=project, code="P1", name_ar="المرحلة الأولى",
                      construction_status=ConstructionStatus.READY, construction_pct=100,
                      delivery_date=date(2025, 12, 31))
        building = Building(phase=phase, code="A")
        utype = UnitType(code=UnitTypeCode.APARTMENT_3BR, name_ar="شقة 3 غرف", bedrooms=3, bathrooms=2)
        unit = Unit(code="A-019", building=building, unit_type=utype, floor=0, area_m2=Decimal("173.00"),
                    garden_m2=Decimal("61.00"), view=ViewType.INTERNAL, finishing=Finishing.FULLY_FINISHED,
                    delivery_date=date(2025, 12, 31))
        plist = PriceList(project=project, version="v2", title_ar="قائمة الأسعار - الإصدار الثاني",
                          kind=PriceListKind.BASE, status=ApprovalStatus.ACTIVE,
                          valid_from=date(2026, 7, 1), valid_until=date(2026, 12, 31))
        plist.prices.append(UnitPrice(unit=unit, price_egp=9_125_000))
        uow.session.add_all([project, utype, plist])
        await uow.commit()
        return Seed(project, unit, plist, building)


async def test_every_table_is_created(db: Database) -> None:
    async with db.session() as s:
        tables = set((await s.execute(text(
            "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"))).scalars())
    assert set(Base.metadata.tables) == tables - {"alembic_version"}
    assert len(Base.metadata.tables) == 50                       # + rental_terms (R1), land_plot (L1), unit_layout +
                                                                 # layout_room (T1), project_masterplan (M1),
                                                                 # project_live_model (M3)


async def test_catalog_graph_and_price_relations(db: Database) -> None:
    await _seed_minimal(db)
    async with db.session() as s:
        unit = await s.scalar(select(Unit).where(Unit.code == "A-019").options(
            selectinload(Unit.building).selectinload(Building.phase), selectinload(Unit.prices)))
    assert unit is not None
    assert unit.building.phase.code == "P1"
    assert unit.prices[0].price_egp == 9_125_000
    assert unit.status is UnitStatus.AVAILABLE                       # default
    assert unit.area_m2 == Decimal("173.00")                         # exact, not a float


async def test_enums_are_stored_as_readable_values(db: Database) -> None:
    await _seed_minimal(db)
    async with db.session() as s:
        raw = (await s.execute(text("SELECT view, finishing, status FROM unit"))).one()
    assert tuple(raw) == ("internal", "fully_finished", "available")


async def test_one_price_per_unit_per_list(db: Database) -> None:
    seeded = await _seed_minimal(db)
    with pytest.raises(IntegrityError):
        async with UnitOfWork(db) as uow:
            uow.session.add(UnitPrice(price_list_id=seeded.plist.id,
                                      unit_id=seeded.unit.id, price_egp=9_950_000))
            await uow.commit()


async def test_price_list_validity_must_be_ordered(db: Database) -> None:
    seeded = await _seed_minimal(db)
    with pytest.raises(CHECK_FAILED):
        async with UnitOfWork(db) as uow:
            uow.session.add(PriceList(project_id=seeded.project.id, version="bad",
                                      title_ar="x", kind=PriceListKind.BASE,
                                      valid_from=date(2026, 12, 31), valid_until=date(2026, 1, 1)))
            await uow.commit()


@pytest.mark.parametrize(("amount", "percent"), [(None, None), (350_000, Decimal("8"))])
async def test_fee_is_amount_xor_percent(db: Database, amount: int | None, percent: Decimal | None) -> None:
    seeded = await _seed_minimal(db)
    with pytest.raises(CHECK_FAILED):
        async with UnitOfWork(db) as uow:
            uow.session.add(Fee(project_id=seeded.project.id, code="x", name_ar="رسوم",
                                amount_egp=amount, percent=percent))
            await uow.commit()


async def test_one_lead_per_customer_per_project(db: Database) -> None:
    seeded = await _seed_minimal(db)
    async with UnitOfWork(db) as uow:
        customer = Customer(full_name="كريم سامي", first_name="كريم", phone_e164="+201012345678",
                            email="karim@example.com", password_hash="x")
        uow.session.add(Lead(customer=customer, project_id=seeded.project.id))
        await uow.commit()
    with pytest.raises(IntegrityError):
        async with UnitOfWork(db) as uow:
            uow.session.add(Lead(customer_id=customer.id, project_id=seeded.project.id))
            await uow.commit()


async def test_booking_idempotency_key_is_unique(db: Database) -> None:
    seeded = await _seed_minimal(db)
    async with UnitOfWork(db) as uow:
        customer = Customer(full_name="هبة علي", first_name="هبة", phone_e164="+201112345678",
                            email="heba@example.com", password_hash="x")
        lead = Lead(customer=customer, project_id=seeded.project.id)
        slot = ViewingSlot(project_id=seeded.project.id, starts_at=NOW + timedelta(days=1),
                           capacity=3)
        uow.session.add_all([lead, slot])
        await uow.flush()
        uow.session.add(Booking(code="B-AAAAAA", lead_id=lead.id, slot_id=slot.id, idempotency_key="t1:book"))
        await uow.commit()
    with pytest.raises(IntegrityError):
        async with UnitOfWork(db) as uow:
            uow.session.add(Booking(code="B-BBBBBB", lead_id=lead.id, slot_id=slot.id, idempotency_key="t1:book"))
            await uow.commit()


async def test_deleting_a_customer_cascades_to_their_crm_data(db: Database) -> None:
    seeded = await _seed_minimal(db)
    async with UnitOfWork(db) as uow:
        customer = Customer(full_name="حسن", first_name="حسن", phone_e164="+201212345678",
                            email="hassan@example.com", password_hash="x")
        lead = Lead(customer=customer, project_id=seeded.project.id)
        lead.preferences.append(LeadPreference(field=PreferenceField.BUDGET_TOTAL, value="9500000",
                                               value_text_ar="9.5 مليون", status=PreferenceStatus.STATED,
                                               updated_at=NOW))
        uow.session.add(lead)
        await uow.commit()
    async with UnitOfWork(db) as uow:
        await uow.session.execute(delete(Customer).where(Customer.id == customer.id))
        await uow.commit()
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(Lead)) == 0
        assert await s.scalar(select(func.count()).select_from(LeadPreference)) == 0


async def test_catalog_cannot_be_deleted_while_units_exist(db: Database) -> None:
    seeded = await _seed_minimal(db)
    with pytest.raises(IntegrityError):
        async with UnitOfWork(db) as uow:
            await uow.session.execute(delete(Building).where(Building.id == seeded.building.id))
            await uow.commit()
