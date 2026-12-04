"""Daleel's flats for rent and plots of land (batch A1, the backend of the agent phase), on flats and plots made the
way the team makes them (over HTTP): the searches name each listing's project and place; the customer's stated
project counts only in its own market, else their stated governorate; rejected listings never come back and
shown ones are marked; a unit of any market has its details; a comparison never mixes markets; and the search
for flats to buy is still exactly what it was. Real MySQL + Redis."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from scripts.add_demo_listings import add as add_demo
from sqlalchemy import func, select

from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import Project, ViewingSlot
from daleel.domain.catalog import UnitSearch
from daleel.domain.crm import PreferenceUpdate
from daleel.domain.enums import (
    ActorType,
    FeedbackReason,
    Furnishing,
    LandUse,
    Market,
    PreferenceField,
    PreferenceStatus,
    UnitFeedback,
    Utilities,
)
from daleel.domain.listings import LandDetails, LandSearch, ListingSort, RentalDetails, RentSearch
from daleel.services.booking import BookingService
from daleel.services.catalog import CatalogService
from daleel.services.crm import CrmService
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.listings import ListingService
from daleel.services.pricing import PricingService
from daleel.services.tickets import TicketDesk
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep
from tests.integration.api.test_lands_api import _plot
from tests.integration.api.test_rentals_api import TERMS, _flat, clean  # noqa: F401  (the fixture)
from tests.integration.api.test_units_desk_api import UNITS

F, S = PreferenceField, PreferenceStatus
pytestmark = pytest.mark.usefixtures("clean")     # extra projects go afterwards


def _services(api: Api) -> tuple[CatalogService, ListingService, CrmService]:
    """What the agent's MCP tools call."""
    pricing = PricingService(api.db, api.container.clock)
    catalog = CatalogService(api.db, pricing, api.container.projects_desk._projects)
    settings = api.container.settings.crm
    desk = TicketDesk(api.container.clock, settings)
    crm = CrmService(api.db, api.container.clock, api.container.projects_desk._projects, desk,
                     HotLeadEvaluator(api.db, api.container.clock, settings, desk))
    return catalog, ListingService(api.db, pricing, catalog), crm


async def _listings(api: Api, tmp_path: Path) -> None:
    """ريحانة (rent, الدقهلية): RR-001 furnished 8,500 / 12 months and RR-002 empty 12,000 / 24 months;
    أرض الجامعة (land, الدقهلية): MG-001, 600 m² for 5,400,000."""
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    flat = await _flat(api, admin, tmp_path)
    assert (await api.http.post(UNITS, headers=admin, json=flat)).status_code == 201
    second = {**flat, "code": "RR-002", "price_egp": 12_000,
              "rent": {"deposit_egp": 24_000, "min_months": 24, "furnishing": "unfurnished"}}
    assert (await api.http.post(UNITS, headers=admin, json=second)).status_code == 201
    assert (await api.http.post(UNITS, headers=admin, json=await _plot(api, admin, tmp_path))).status_code == 201


async def _prefs(crm: CrmService, customer: uuid.UUID, *updates: tuple[PreferenceField, PreferenceStatus,
                                                                         str | None]) -> None:
    await crm.save_preferences(customer, [PreferenceUpdate(field=f, status=s, value=v) for f, s, v in updates],
                               actor=ActorType.AGENT)


async def test_flats_for_rent_by_what_the_customer_said(api: Api, tmp_path: Path) -> None:
    await _listings(api, tmp_path)
    _, listings, crm = _services(api)

    r = await listings.search_rentals(RentSearch())
    [group] = r.groups
    assert (group.project_code, group.project_name_ar, group.place_ar) == ("RR", "ريحانة", "المنصورة، الدقهلية")
    first = group.units[0]
    assert (first.unit_code, first.monthly_rent_egp, first.deposit_egp, first.min_months, first.furnishing_ar) == \
        ("RR-001", 8_500, 17_000, 12, "مفروشة")
    assert [u.unit_code for u in group.units] == ["RR-001", "RR-002"]                    # cheapest first
    assert [u.unit_code for u in (await listings.search_rentals(
        RentSearch(sort_by=ListingSort.PRICE_DESC))).groups[0].units] == ["RR-002", "RR-001"]

    async def codes(q: RentSearch, customer: uuid.UUID | None = None) -> list[str]:
        return [u.unit_code for g in (await listings.search_rentals(q, customer)).groups for u in g.units]

    assert await codes(RentSearch(furnishings=[Furnishing.FURNISHED])) == ["RR-001"]
    assert await codes(RentSearch(months_max=12)) == ["RR-001"]             # RR-002 needs 24 months
    assert await codes(RentSearch(rent_max_egp=10_000)) == ["RR-001"]
    assert await codes(RentSearch(deposit_max_egp=20_000)) == ["RR-001"]                 # RR-002's is 24,000
    assert await codes(RentSearch(deposit_max_egp=15_000)) == []
    assert await codes(RentSearch(rent_max_egp=12_000)) == ["RR-002", "RR-001"]          # closest under the ceiling
    near = await listings.search_rentals(RentSearch(rent_max_egp=8_000))
    assert near.total_matches == 0 and [u.unit_code for u in near.alternatives[0].units] == ["RR-001"]  # +6%
    assert (await listings.search_rentals(RentSearch(rent_max_egp=7_000))).alternatives == ()           # > 10%

    customer, _ = await api.customer(1)
    await crm.record_unit_feedback(customer, "RR-002", UnitFeedback.REJECTED, FeedbackReason.PRICE,
                                   actor=ActorType.AGENT)
    await crm.record_unit_feedback(customer, "RR-001", UnitFeedback.SHOWN, FeedbackReason.NONE,
                                   actor=ActorType.AGENT)
    mine = await listings.search_rentals(RentSearch(), customer)
    assert [u.unit_code for u in mine.groups[0].units] == ["RR-001"] and mine.excluded_rejected == 1
    assert mine.groups[0].units[0].previously_shown is True


async def test_plots_of_land_by_use_utilities_area_and_budget(api: Api, tmp_path: Path) -> None:
    await _listings(api, tmp_path)
    _, listings, _ = _services(api)

    [group] = (await listings.search_lands(LandSearch())).groups
    plot = group.units[0]
    assert (group.project_code, group.project_name_ar) == ("MG", "أرض الجامعة")
    assert (plot.unit_code, plot.price_egp, plot.price_per_m2_egp, plot.land_use_ar, plot.utilities_ar) == \
        ("MG-001", 5_400_000, 9_000, "سكني", "مرافق كاملة")

    async def codes(q: LandSearch) -> list[str]:
        return [u.unit_code for g in (await listings.search_lands(q)).groups for u in g.units]

    assert await codes(LandSearch(land_uses=[LandUse.RESIDENTIAL], utilities=Utilities.FULL)) == ["MG-001"]
    assert await codes(LandSearch(land_uses=[LandUse.COMMERCIAL])) == []
    assert await codes(LandSearch(area_min_m2=500, area_max_m2=700)) == ["MG-001"]
    assert await codes(LandSearch(area_min_m2=700)) == []
    assert await codes(LandSearch(budget_max_egp=5_000_000)) == []
    near = await listings.search_lands(LandSearch(budget_max_egp=5_000_000))
    assert [u.unit_code for u in near.alternatives[0].units] == ["MG-001"]                 # 8% above
    assert await codes(LandSearch()) == ["MG-001"] and await codes(LandSearch(exclude_codes=["mg-001"])) == []


async def test_the_project_counts_in_its_own_market_else_the_governorate(api: Api,
                                                                       tmp_path: Path) -> None:
    await _listings(api, tmp_path)
    catalog, listings, crm = _services(api)
    customer, _ = await api.customer(1)
    everything = (await catalog.search(UnitSearch(), customer)).total_matches
    assert everything > 0

    await _prefs(crm, customer, (F.PROJECT, S.STATED, "RR"))           # a rent project...
    sale = await catalog.search(UnitSearch(), customer)
    assert sale.project_scope is None and sale.total_matches == everything    # ...says nothing about flats to buy
    rent = await listings.search_rentals(RentSearch(), customer)
    assert rent.project_scope == "RR" and rent.total_matches == 2
    lands = await listings.search_lands(LandSearch(), customer)
    assert lands.project_scope is None and lands.total_matches == 1

    await _prefs(crm, customer, (F.PROJECT, S.DONT_CARE, None), (F.GOVERNORATE, S.STATED, "cairo"))
    rent = await listings.search_rentals(RentSearch(), customer)
    assert (rent.governorate_scope, rent.total_matches, rent.groups) == ("القاهرة", 0, ())
    assert (await catalog.search(UnitSearch(), customer)).total_matches == everything       # دليل is in Cairo
    assert (await listings.search_lands(LandSearch(), customer)).total_matches == 0

    await _prefs(crm, customer, (F.GOVERNORATE, S.STATED, "dakahlia"))
    assert (await catalog.search(UnitSearch(), customer)).total_matches == 0
    assert (await listings.search_rentals(RentSearch(), customer)).total_matches == 2
    assert (await listings.search_lands(LandSearch(), customer)).governorate_scope == "الدقهلية"

    guessed, _ = await api.customer(2)
    await _prefs(crm, guessed, (F.GOVERNORATE, S.INFERRED, "cairo"))    # a guess never narrows a search
    assert (await listings.search_rentals(RentSearch(), guessed)).governorate_scope is None
    with pytest.raises(ValueError):
        PreferenceUpdate(field=F.GOVERNORATE, status=S.STATED, value="المنصورة")     # the model sends a code


async def test_details_of_any_market_and_comparisons_within_one(api: Api, tmp_path: Path) -> None:
    await _listings(api, tmp_path)
    catalog, listings, _ = _services(api)

    flat = await listings.details("rr-001")
    assert isinstance(flat, RentalDetails)
    assert (flat.market, flat.project_name_ar, flat.place_ar, flat.monthly_rent_egp, flat.deposit_egp) == \
        (Market.RENT, "ريحانة", "المنصورة، الدقهلية", 8_500, 17_000)
    plot = await listings.details("MG-001")
    assert isinstance(plot, LandDetails) and (plot.market, plot.price_per_m2_egp) == (Market.LAND, 9_000)
    sale = await listings.details("A-019")
    assert sale == await catalog.details("A-019")                    # a flat to buy: exactly what it was
    with pytest.raises(NotFound):
        await listings.details("RR-999")

    both = await listings.compare(["RR-001", "RR-002"])
    assert both.market is Market.RENT and [u.unit_code for u in both.rentals] == ["RR-001", "RR-002"]
    assert (await listings.compare(["A-019", "A-116"])).sale == await catalog.compare(["A-019", "A-116"])
    for mixed in (["RR-001", "A-019"], ["MG-001", "RR-001"]):
        with pytest.raises(ValidationFailed, match="نفس النوع"):
            await listings.compare(mixed)


async def test_a_flat_for_rent_and_a_plot_have_viewing_times_in_their_own_project(api: Api, tmp_path: Path) -> None:
    """Their projects never had slots planned: the first ask plans them (the main project's stay as they are)."""
    await _listings(api, tmp_path)
    bookings = BookingService(api.db, api.container.clock, api.container.settings.booking)
    for code in ("RR-001", "MG-001"):
        assert await bookings.free_slots(code)
    async with api.db.session() as s:
        per_project = dict((await s.execute(
            select(Project.code, func.count(ViewingSlot.id)).join(ViewingSlot, ViewingSlot.project_id == Project.id)
            .where(Project.code.in_(["RR", "MG"])).group_by(Project.code))).all())
    assert set(per_project) == {"RR", "MG"} and per_project["RR"] == per_project["MG"]


async def test_the_demo_script_adds_ten_flats_and_ten_plots_like_the_form(api: Api, tmp_path: Path) -> None:
    """scripts.add_demo_listings: through the staff form's own service, the first unit's photos and video, a live
    price; a second run adds nothing."""
    await _listings(api, tmp_path)                    # RR-001, RR-002 (taken: skipped) and MG-001 to start from
    assert await add_demo(api.container, "RR", "MG") == 19
    assert await add_demo(api.container, "RR", "MG") == 0
    _, listings, _ = _services(api)
    rent = await listings.search_rentals(RentSearch(), per_project=100, max_cards=100)
    lands = await listings.search_lands(LandSearch(), per_project=100, max_cards=100)
    assert rent.total_matches == 11 and lands.total_matches == 11
    assert (await listings.details("RR-007")).furnishing_ar == "مفروشة"           # type: ignore[union-attr]
    plot = await listings.details("MG-009")
    assert isinstance(plot, LandDetails)
    assert (plot.land_use_ar, plot.build_ratio_pct, plot.floors_above_ground, plot.price_egp, plot.price_per_m2_egp) \
        == ("تجاري", 70, 3, 9_000_000, 15_000)
    assert (await listings.compare(["RR-001", "RR-004", "RR-006"])).market is Market.RENT
