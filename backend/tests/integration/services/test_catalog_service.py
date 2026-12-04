"""CatalogService on the seeded data: filters, budget, ordering, blocked prices never leak — and, for a customer,
the CRM decides the project scope, hides rejected units, marks shown ones and ranks by their saved preferences."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from daleel.core.clock import FixedClock
from daleel.core.config import CrmSettings
from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import Building, Customer, Phase, Project, Unit
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.catalog import PER_PROJECT, SearchResult, SortBy, UnitSearch
from daleel.domain.crm import PreferenceUpdate
from daleel.domain.enums import (
    ActorType,
    ConstructionStatus,
    FeedbackReason,
    Finishing,
    Governorate,
    PreferenceField,
    PreferenceStatus,
    UnitFeedback,
    UnitStatus,
    UnitTypeCode,
    ViewType,
)
from daleel.domain.pricing import QuoteStatus
from daleel.services.catalog import CatalogService
from daleel.services.crm import CrmService
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.leads import ProjectDirectory
from daleel.services.pricing import PricingService
from daleel.services.tickets import TicketDesk

CAIRO = ZoneInfo("Africa/Cairo")
CLOCK = FixedClock(datetime(2026, 10, 12, 12, 0, tzinfo=CAIRO), CAIRO)
F, S = PreferenceField, PreferenceStatus


@pytest.fixture
def catalog(seeded_db: Database) -> CatalogService:
    return CatalogService(seeded_db, PricingService(seeded_db, CLOCK), ProjectDirectory(seeded_db, "DALEEL"))


@pytest.fixture
def crm(seeded_db: Database) -> CrmService:
    desk = TicketDesk(CLOCK, CrmSettings())
    return CrmService(seeded_db, CLOCK, ProjectDirectory(seeded_db, "DALEEL"), desk,
                      HotLeadEvaluator(seeded_db, CLOCK, CrmSettings(), desk))


async def _customer(db: Database) -> uuid.UUID:
    async with UnitOfWork(db) as uow:
        c = Customer(full_name="سلمى أحمد", first_name="سلمى", phone_e164="+201055544433", email="s@example.com",
                     password_hash="x")
        uow.session.add(c)
        await uow.commit()
        return c.id


async def _prefs(crm: CrmService, customer: uuid.UUID, *updates: tuple[PreferenceField, PreferenceStatus,
                                                                         str | None]) -> None:
    await crm.save_preferences(customer, [PreferenceUpdate(field=f, status=s, value=v) for f, s, v in updates],
                               actor=ActorType.AGENT)


async def _second_project(db: Database) -> None:
    """NOVA: one ready 2-bedroom unit, bigger than any in DALEEL, with no price yet."""
    async with UnitOfWork(db) as uow:
        project = Project(code="NOVA", name_ar="نوفا", developer_ar="مطور", city_ar="القاهرة", district_ar="التجمع",
                          governorate=Governorate.CAIRO, total_area_feddan=Decimal(10))
        phase = Phase(project=project, code="P1", name_ar="المرحلة الأولى",
                      construction_status=ConstructionStatus.READY, construction_pct=100,
                      delivery_date=date(2026, 1, 1))
        building = Building(phase=phase, code="N")
        uow.session.add_all([project, phase, building, Unit(
            code="N-101", building=building, unit_type_code=UnitTypeCode.APARTMENT_2BR, floor=1,
            area_m2=Decimal(150), view=ViewType.GARDEN, finishing=Finishing.FULLY_FINISHED,
            delivery_date=date(2026, 1, 1))])
        await uow.commit()


async def _all(catalog: CatalogService, q: UnitSearch, customer: uuid.UUID | None = None) -> SearchResult:
    """Every match, no cut (like a staff listing) — to check a rule on ALL results, not just the best 3."""
    return await catalog.search(q, customer, per_project=100, max_cards=100)


# ------------------------------------------------------------------ filters (anonymous search)
async def test_type_and_phase_best_three_cheapest_first(catalog: CatalogService) -> None:
    r = await catalog.search(UnitSearch(unit_types=[UnitTypeCode.APARTMENT_3BR], phases=["p1"]))
    assert r.total_matches == 11 and len(r.units) == PER_PROJECT == 3                  # best 3 of 11
    assert [u.unit_code for u in r.units[:2]] == ["B-418", "A-116"]
    assert r.units[0].price_egp == 7_355_000
    prices = [u.price_egp or 0 for u in r.units]
    assert prices == sorted(prices)                                                      # nothing saved → cheapest


async def test_results_are_grouped_by_project(catalog: CatalogService) -> None:
    r = await catalog.search(UnitSearch(unit_types=[UnitTypeCode.APARTMENT_3BR], phases=["P1"]))
    [group] = r.groups
    assert (group.project_code, group.project_name_ar, group.total_matches) == ("DALEEL", "دليل", 11)
    assert r.project_scope is None and r.projects_not_shown == () and r.alternatives == ()


async def test_exclude_codes_brings_the_next_ones(catalog: CatalogService) -> None:
    q = UnitSearch(unit_types=[UnitTypeCode.APARTMENT_3BR], phases=["P1"])
    first = await catalog.search(q)
    shown = [u.unit_code for u in first.units]
    more = await catalog.search(q.model_copy(update={"exclude_codes": [c.lower() for c in shown]}))
    assert more.total_matches == first.total_matches - 3
    assert not {u.unit_code for u in more.units} & set(shown)


async def test_only_available_units_are_returned(catalog: CatalogService) -> None:
    r = await _all(catalog, UnitSearch(sort_by=SortBy.DELIVERY_ASC))
    details = [await catalog.details(u.unit_code) for u in r.units]
    assert all(d.status is UnitStatus.AVAILABLE for d in details)
    assert r.total_matches + r.excluded_unpriced == 100                        # 100 available in the master data


async def test_budget_excludes_units_whose_price_cannot_be_quoted(catalog: CatalogService) -> None:
    r = await catalog.search(UnitSearch(budget_max_egp=4_500_000))
    assert [u.unit_code for u in r.units] == ["C-302", "E-210", "E-309"]           # closest under the budget first
    assert all(u.price_egp is not None and u.price_egp <= 4_500_000 for u in r.units)
    prices = [u.price_egp or 0 for u in r.units]
    assert prices == sorted(prices, reverse=True)
    cheapest = await catalog.search(UnitSearch(budget_max_egp=4_500_000, sort_by=SortBy.PRICE_ASC))
    assert [u.unit_code for u in cheapest.units] == ["E-309", "E-210", "C-302"]      # asked for cheapest: still works
    assert r.excluded_unpriced == 6                                            # the 6 addendum-conflict units


async def test_without_price_filters_a_blocked_unit_is_listed_without_its_price(catalog: CatalogService) -> None:
    r = await _all(catalog, UnitSearch(unit_types=[UnitTypeCode.APARTMENT_2BR], phases=["P1"],
                                       sort_by=SortBy.AREA_DESC))
    b405 = next(u for u in r.units if u.unit_code == "B-405")
    assert (b405.price_status, b405.price_egp) == (QuoteStatus.CONFLICTING_SOURCES, None)
    assert r.excluded_unpriced == 0


async def test_physical_filters_combine(catalog: CatalogService) -> None:
    r = await _all(catalog, UnitSearch(ready_now=True, views=[ViewType.GARDEN], garden_required=True))
    assert r.total_matches > 0
    for u in r.units:
        assert u.construction_status is ConstructionStatus.READY
        assert u.view is ViewType.GARDEN and u.garden_m2 > 0


async def test_impossible_combination_returns_nothing(catalog: CatalogService) -> None:
    r = await catalog.search(UnitSearch(unit_types=[UnitTypeCode.TOWNHOUSE], ready_now=True))
    assert (r.total_matches, r.groups, r.alternatives) == (0, (), ())                   # no budget → no alternatives


async def test_delivery_deadline(catalog: CatalogService) -> None:
    r = await _all(catalog, UnitSearch(delivery_by=date(2028, 1, 1)))
    assert all(u.delivery_date <= date(2028, 1, 1) for u in r.units)
    assert {u.phase_code for u in r.units} <= {"P1", "P2"}


def test_inverted_ranges_are_rejected_before_any_query() -> None:
    with pytest.raises(ValidationError):
        UnitSearch(budget_min_egp=9_000_000, budget_max_egp=5_000_000)


def test_the_model_cannot_ask_for_more_cards() -> None:
    with pytest.raises(ValidationError):
        UnitSearch.model_validate({"limit": 50})                                        # the cut is the service's


# ------------------------------------------------------------------ nearest alternatives
async def test_nothing_within_budget_gives_the_nearest_units_at_most_10_percent_above(catalog: CatalogService) -> None:
    cheapest = (await catalog.search(UnitSearch(sort_by=SortBy.PRICE_ASC))).units[0].price_egp
    assert cheapest is not None
    budget = int(cheapest / 1.05)                                       # just below the cheapest unit
    r = await catalog.search(UnitSearch(budget_max_egp=budget))
    assert r.total_matches == 0 and r.alternatives
    for alt in r.alternatives:
        assert alt.price_egp is not None and budget < alt.price_egp <= budget * 1.10
        assert alt.over_budget_egp == alt.price_egp - budget
    assert [a.price_egp for a in r.alternatives] == sorted(a.price_egp or 0 for a in r.alternatives)
    assert r.alternatives[0].price_egp == cheapest


async def test_no_alternative_further_than_10_percent(catalog: CatalogService) -> None:
    r = await catalog.search(UnitSearch(budget_max_egp=1_000_000))
    assert (r.total_matches, r.alternatives) == (0, ())


# ------------------------------------------------------------------ shaped by the customer's CRM record
async def test_rejected_units_are_never_offered_but_still_describable(catalog: CatalogService, crm: CrmService,
                                                                       seeded_db: Database) -> None:
    salma = await _customer(seeded_db)
    await crm.record_unit_feedback(salma, "B-418", UnitFeedback.REJECTED, FeedbackReason.PRICE,
                                   actor=ActorType.AGENT)
    r = await catalog.search(UnitSearch(unit_types=[UnitTypeCode.APARTMENT_3BR], phases=["P1"]), salma)
    assert "B-418" not in [u.unit_code for u in r.units]
    assert (r.total_matches, r.excluded_rejected) == (10, 1)
    assert (await catalog.details("B-418")).unit_code == "B-418"                       # asked by name: fine


async def test_units_shown_before_come_back_marked(catalog: CatalogService, crm: CrmService,
                                                   seeded_db: Database) -> None:
    salma = await _customer(seeded_db)
    await crm.record_unit_feedback(salma, "A-116", UnitFeedback.SHOWN, FeedbackReason.NONE, actor=ActorType.AGENT)
    r = await catalog.search(UnitSearch(unit_types=[UnitTypeCode.APARTMENT_3BR], phases=["P1"]), salma)
    flags = {u.unit_code: u.previously_shown for u in r.units}
    assert flags["A-116"] is True and flags["B-418"] is False


async def test_best_match_ranks_by_saved_preferences_and_says_which(catalog: CatalogService, crm: CrmService,
                                                                    seeded_db: Database) -> None:
    salma = await _customer(seeded_db)
    await _prefs(crm, salma, (F.VIEW, S.STATED, "garden"), (F.GARDEN_REQUIRED, S.STATED, "true"))
    r = await _all(catalog, UnitSearch(unit_types=[UnitTypeCode.APARTMENT_2BR]), salma)
    scores = [len(u.matched) for u in r.units]
    assert scores == sorted(scores, reverse=True)                                       # most preferences first
    assert set(r.units[0].matched) == {F.VIEW, F.GARDEN_REQUIRED}
    for u in r.units:                                                                   # `matched` tells the truth
        assert (F.VIEW in u.matched) == (u.view is ViewType.GARDEN)
        assert (F.GARDEN_REQUIRED in u.matched) == (u.garden_m2 > 0)
    cheapest = (await catalog.search(UnitSearch(unit_types=[UnitTypeCode.APARTMENT_2BR],
                                                sort_by=SortBy.PRICE_ASC))).units[0]
    assert r.units[0].unit_code != cheapest.unit_code                                   # fit beats price


async def test_a_preference_sent_as_a_filter_is_not_counted_again(catalog: CatalogService, crm: CrmService,
                                                                  seeded_db: Database) -> None:
    salma = await _customer(seeded_db)
    await _prefs(crm, salma, (F.VIEW, S.STATED, "garden"), (F.FLOOR_PREF, S.STATED, "ground"))
    r = await _all(catalog, UnitSearch(views=[ViewType.GARDEN]), salma)
    assert all(F.VIEW not in u.matched for u in r.units)
    assert all((F.FLOOR_PREF in u.matched) == (u.floor == 0) for u in r.units)


async def test_unsure_guesses_do_not_rank(catalog: CatalogService, crm: CrmService, seeded_db: Database) -> None:
    salma = await _customer(seeded_db)
    await _prefs(crm, salma, (F.VIEW, S.INFERRED_LOW_CONF, "pool"))
    r = await _all(catalog, UnitSearch(unit_types=[UnitTypeCode.APARTMENT_2BR]), salma)
    assert all(u.matched == () for u in r.units)


# ------------------------------------------------------------------ project scope (two projects)
async def test_open_scope_groups_projects_best_first(catalog: CatalogService, seeded_db: Database) -> None:
    await _second_project(seeded_db)
    r = await catalog.search(UnitSearch(unit_types=[UnitTypeCode.APARTMENT_2BR], sort_by=SortBy.AREA_DESC))
    assert [g.project_code for g in r.groups] == ["NOVA", "DALEEL"]                     # N-101 is the biggest
    assert [len(g.units) for g in r.groups] == [1, 3]                                   # flexible: 1 here, 3 there
    capped = await catalog.search(UnitSearch(unit_types=[UnitTypeCode.APARTMENT_2BR], sort_by=SortBy.AREA_DESC),
                                  max_cards=1)
    assert ([g.project_code for g in capped.groups], capped.projects_not_shown) == (["NOVA"], ("DALEEL",))


async def test_a_stated_project_locks_the_search_even_if_the_model_sends_nothing(
        catalog: CatalogService, crm: CrmService, seeded_db: Database) -> None:
    await _second_project(seeded_db)
    salma = await _customer(seeded_db)
    await _prefs(crm, salma, (F.PROJECT, S.STATED, "daleel"))
    r = await catalog.search(UnitSearch(unit_types=[UnitTypeCode.APARTMENT_2BR], sort_by=SortBy.AREA_DESC), salma)
    assert r.project_scope == "DALEEL" and [g.project_code for g in r.groups] == ["DALEEL"]
    await _prefs(crm, salma, (F.PROJECT, S.DONT_CARE, None))                            # "مش فارق" → open again
    r = await catalog.search(UnitSearch(unit_types=[UnitTypeCode.APARTMENT_2BR], sort_by=SortBy.AREA_DESC), salma)
    assert r.project_scope is None and [g.project_code for g in r.groups] == ["NOVA", "DALEEL"]


async def test_a_made_up_project_cannot_be_saved(crm: CrmService, seeded_db: Database) -> None:
    salma = await _customer(seeded_db)
    with pytest.raises(NotFound, match="ZETA"):
        await _prefs(crm, salma, (F.PROJECT, S.STATED, "ZETA"))
    assert all(p.field is not F.PROJECT for p in (await crm.profile(salma)).preferences)


# ------------------------------------------------------------------ details / compare
async def test_details_of_a_sold_unit(catalog: CatalogService) -> None:
    d = await catalog.details("e-508")
    assert d.status is UnitStatus.SOLD and d.price_egp is None
    assert d.price_status is QuoteStatus.UNIT_UNAVAILABLE


async def test_compare_keeps_order_and_deduplicates(catalog: CatalogService) -> None:
    units = await catalog.compare(["A-019", "b-405", "A-019"])
    assert [u.unit_code for u in units] == ["A-019", "B-405"]
    assert units[0].price_egp == 9_125_000 and units[1].price_egp is None


async def test_compare_needs_two_to_four_known_units(catalog: CatalogService) -> None:
    with pytest.raises(ValidationFailed):
        await catalog.compare(["A-019"])
    with pytest.raises(NotFound, match="Z-999"):
        await catalog.compare(["A-019", "Z-999"])
