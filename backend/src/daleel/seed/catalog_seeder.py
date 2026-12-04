"""Writes the validated master data into MySQL in ONE transaction.

Idempotent: if the project already exists the seeder does nothing (re-running never duplicates rows).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select

from daleel.core.ids import new_id
from daleel.core.logging import get_logger
from daleel.db.models import (
    BookingTerms,
    Building,
    Fee,
    PaymentPlan,
    Phase,
    PlanPhaseRule,
    PriceList,
    Project,
    Unit,
    UnitPrice,
    UnitType,
)
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import FeeRecurrence, Market, PriceListKind
from daleel.seed.sources import MasterData

log = get_logger(__name__)

PROJECT_CODE = "DALEEL"


@dataclass
class SeedReport:
    already_seeded: bool = False
    counts: dict[str, int] = field(default_factory=dict)


class CatalogSeeder:
    def __init__(self, db: Database, data: MasterData) -> None:
        self._db = db
        self._data = data

    async def run(self) -> SeedReport:
        async with UnitOfWork(self._db) as uow:
            if await uow.session.scalar(select(Project.id).where(Project.code == PROJECT_CODE)):
                log.info("seed_skipped", reason="project already exists")
                return SeedReport(already_seeded=True)

            project = self._project()
            phases = self._phases(project)
            buildings = {b.code: b for p in phases.values() for b in p.buildings}
            types = self._unit_types()
            units = self._units(buildings, types)
            price_lists = self._price_lists(project, units)
            plans = self._payment_plans(phases)
            fees = self._fees(project)
            terms = self._booking_terms(project)

            uow.session.add_all([project, *types.values(), *price_lists, *plans, *fees, terms])
            await uow.commit()

        report = SeedReport(counts={
            "phases": len(phases), "buildings": len(buildings), "unit_types": len(types), "units": len(units),
            "price_lists": len(price_lists), "unit_prices": sum(len(p.prices) for p in price_lists),
            "payment_plans": len(plans), "fees": len(fees),
        })
        log.info("seed_done", data_version=self._data.facts.data_version, **report.counts)
        return report

    # ---------------------------------------------------------------- builders (pure: no I/O)
    def _project(self) -> Project:
        """The id is set up-front because fees/terms reference project_id before anything is flushed."""
        p = self._data.facts.project
        return Project(id=new_id(), code=PROJECT_CODE, name_ar=p.name_ar, developer_ar=p.developer_ar,
                       governorate=p.governorate, city_ar=p.city_ar, district_ar=p.district_ar,
                       total_area_feddan=p.total_area_feddan, market=Market.SALE)

    def _phases(self, project: Project) -> dict[str, Phase]:
        out: dict[str, Phase] = {}
        for f in self._data.facts.phases:
            phase = Phase(project=project, code=f.phase_id, name_ar=f.name_ar, construction_status=f.status,
                          construction_pct=f.construction_pct, delivery_date=f.delivery_date)
            phase.buildings = [Building(code=b) for b in f.buildings]
            out[f.phase_id] = phase
        return out

    def _unit_types(self) -> dict[str, UnitType]:
        return {code: UnitType(code=code, name_ar=t.type_ar, bedrooms=t.bedrooms, bathrooms=t.bathrooms)
                for code, t in self._data.facts.unit_types.items()}

    def _units(self, buildings: dict[str, Building], types: dict[str, UnitType]) -> dict[str, Unit]:
        return {r.unit_id: Unit(code=r.unit_id, building=buildings[r.building], unit_type=types[r.unit_type],
                                floor=r.floor, area_m2=r.area_m2, garden_m2=r.garden_m2, view=r.view,
                                finishing=r.finishing, delivery_date=r.delivery_date, status=r.status)
                for r in self._data.units}

    def _price_lists(self, project: Project, units: dict[str, Unit]) -> list[PriceList]:
        rows = {r.unit_id: r for r in self._data.units}
        addendum = {a.unit_id: a.price_addendum for a in self._data.facts.addendum_prices}
        out = []
        for f in self._data.facts.price_lists:
            is_addendum = f.version.endswith("addendum")
            plist = PriceList(project=project, version=f.version, title_ar=f.title_ar,
                              kind=PriceListKind.ADDENDUM if is_addendum else PriceListKind.BASE,
                              status=f.approval_status, valid_from=f.valid_from, valid_until=f.valid_until)
            if is_addendum:
                prices = addendum
            else:
                prices = {code: (rows[code].price_v1 if f.version == "v1" else rows[code].price_v2) for code in rows}
            plist.prices = [UnitPrice(unit=units[code], price_egp=price) for code, price in prices.items()]
            out.append(plist)
        return out

    def _payment_plans(self, phases: dict[str, Phase]) -> list[PaymentPlan]:
        out = []
        for f in self._data.facts.payment_plans:
            plan = PaymentPlan(code=f.plan_id, name_ar=f.name_ar, down_payment_pct=f.down_payment_pct,
                               years=f.years, frequency=f.frequency)
            plan.phase_rules = [PlanPhaseRule(phase=phases[ph], discount_pct=f.discount_pct.get(ph, Decimal(0)))
                                for ph in f.phases]
            out.append(plan)
        return out

    def _fees(self, project: Project) -> list[Fee]:
        f = self._data.facts.fees
        once, yearly = FeeRecurrence.ONCE, FeeRecurrence.YEARLY
        return [
            Fee(project_id=project.id, code="maintenance_deposit", name_ar="وديعة الصيانة",
                percent=f.maintenance_deposit_pct, recurrence=once, note_ar="تُسدد عند الاستلام"),
            Fee(project_id=project.id, code="garage", name_ar="جراج",
                amount_egp=f.garage_price, recurrence=once, optional=True),
            Fee(project_id=project.id, code="club_membership", name_ar="عضوية النادي",
                amount_egp=f.club_membership, recurrence=once, optional=True),
            Fee(project_id=project.id, code="club_annual", name_ar="اشتراك النادي السنوي",
                amount_egp=f.club_annual_fee, recurrence=yearly, optional=True),
            Fee(project_id=project.id, code="contract_admin", name_ar="مصاريف إدارية للعقد",
                amount_egp=f.contract_admin_fee, recurrence=once),
            Fee(project_id=project.id, code="transfer", name_ar="رسوم التنازل",
                percent=f.transfer_fee_pct, recurrence=once, optional=True, note_ar="عند بيع الوحدة لطرف تالت"),
        ]

    def _booking_terms(self, project: Project) -> BookingTerms:
        t = self._data.facts.booking_terms
        return BookingTerms(project_id=project.id, reservation_deposit_egp=t.reservation_deposit,
                            reservation_hold_days=t.reservation_hold_days,
                            contract_deadline_days=t.contract_deadline_days,
                            post_contract_cancellation_pct=t.post_contract_cancellation_deduction_pct,
                            delivery_grace_months=t.delivery_grace_months,
                            late_installment_pct_monthly=t.late_installment_penalty_pct_monthly)
