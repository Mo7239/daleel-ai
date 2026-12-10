"""Which markets a customer is after (batch R3): the faded shares, the markets the home page shows and how deep —
and each market scored on its own (a rental never measured by a purchase budget, a plot only by it)."""
from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from daleel.domain.enums import Market, PreferenceField
from daleel.services.interest import MarketMix, MarketRows, Touch, describe, mix, plan
from daleel.services.recommender import Item, Liked, Profile, Signal, similarity, stated_fit

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)
SALE, RENT, LAND = Market.SALE, Market.RENT, Market.LAND
ALL = [SALE, RENT, LAND]


def touches(market: Market, weight: float, days_ago: float, n: int = 1) -> list[Touch]:
    return [Touch(market, weight, NOW - timedelta(days=days_ago))] * n


def shown(m: MarketMix, available: list[Market] = ALL) -> list[tuple[str, bool]]:
    return [(r.market.value, r.full) for r in plan(m, available, 0.20)]


# ------------------------------------------------------------------------------------------------ the mix
def test_the_shares_fade_by_the_half_life() -> None:
    m = mix([*touches(RENT, 4, 0), *touches(SALE, 4, 7)], NOW, 7)          # a week old: half
    assert m.share(RENT) == pytest.approx(2 / 3) and m.share(SALE) == pytest.approx(1 / 3)
    assert m.total == pytest.approx(6) and describe(m) == "rent 67% · sale 33%"


def test_nothing_known_and_odd_touches() -> None:
    assert not mix([], NOW, 7).known and describe(MarketMix()) == "nothing yet"
    assert not mix(touches(SALE, 0, 0), NOW, 7).known                       # no weight: nothing
    future = mix(touches(LAND, 2, -3), NOW, 7)                               # a clock ahead: counts as now
    assert future.total == pytest.approx(2) and future.share(LAND) == 1


# ------------------------------------------------------------------------------------------------ the plan
def test_the_customers_story_tips_the_home_page() -> None:
    """Renting only → renting and buying → buying only once renting fades → land joins and takes over."""
    renting = touches(RENT, 1, 0, 6)
    assert shown(mix(renting, NOW, 7)) == [("rent", True)]

    both = [*renting, *touches(SALE, 1, 0, 3)]                              # 6 : 3
    assert shown(mix(both, NOW, 7)) == [("rent", True), ("sale", False)]

    weeks_later = [*touches(RENT, 1, 21, 6), *touches(SALE, 1, 0, 6)]       # renting 3 weeks old: 0.75 : 6
    assert shown(mix(weeks_later, NOW, 7)) == [("sale", True)]

    land_too = [*touches(SALE, 1, 0, 4), *touches(LAND, 1, 0, 3)]
    assert shown(mix(land_too, NOW, 7)) == [("sale", True), ("land", False)]
    land_only = [*touches(SALE, 1, 14, 4), *touches(LAND, 1, 0, 6)]         # 1 : 6
    assert shown(mix(land_only, NOW, 7)) == [("land", True)]

    three = [*touches(SALE, 1, 0, 3), *touches(RENT, 1, 0, 3), *touches(LAND, 1, 0, 3)]
    assert shown(mix(three, NOW, 7)) == [("sale", False), ("rent", False), ("land", False)]   # a tie: sale first


def test_the_plan_edges() -> None:
    cold = MarketMix()
    assert shown(cold) == [("sale", True), ("rent", False), ("land", False)]   # nothing known: everything
    assert shown(cold, [RENT, LAND]) == [("rent", True), ("land", False)]
    assert plan(cold, [], 0.2) == []
    gone = mix(touches(LAND, 1, 0, 9), NOW, 7)                               # their market has nothing left
    assert shown(gone, [SALE, RENT]) == [("sale", True), ("rent", False)]
    spread = MarketMix(shares={SALE: 0.4, RENT: 0.35, LAND: 0.25}, total=5)
    assert plan(spread, ALL, 0.30) == [MarketRows(SALE, False), MarketRows(RENT, False)]
    thin = MarketMix(shares={SALE: 0.15, RENT: 0.85}, total=5)
    assert shown(thin, [SALE]) == [("sale", True)]                           # the only one there is


# ------------------------------------------------------------------------------------------------ the markets
def item(code: str, market: Market, price: int, *, area: float = 120, unit_type: str = "apartment_3br",
         furnishing: str | None = None, land_use: str | None = None, utilities: str | None = None) -> Item:
    return Item(code=code, unit_type=unit_type, type_ar="شقة 3 غرف", bedrooms=3, price=price, area=area,
                garden=False, floor=2, view="garden", finishing="fully_finished", phase="P1", ready=True,
                delivery=date(2026, 12, 1), market=market, furnishing=furnishing, land_use=land_use,
                utilities=utilities)


def test_each_market_is_measured_by_what_matters_there() -> None:
    prefs = {PreferenceField.BUDGET_TOTAL: "5000000", PreferenceField.UNIT_TYPE: "apartment_3br",
             PreferenceField.READY_NOW: "true"}
    flat = item("RR-1", RENT, 9_000, furnishing="furnished")
    fit, best = stated_fit(flat, prefs, 0.05) or (0, None)
    assert fit == 1 and best is PreferenceField.UNIT_TYPE                  # a month's rent vs a budget: not asked
    plot = item("MG-1", LAND, 6_000_000, unit_type="land_plot", land_use="residential", utilities="full")
    assert stated_fit(plot, {PreferenceField.UNIT_TYPE: "apartment_3br"}, 0.05) is None   # a flat's type: no
    over = stated_fit(plot, prefs, 0.05)
    assert over is not None and over[0] == 0.0                              # 20% over the purchase budget

    assert similarity(flat, replace(flat, market=SALE)) == 0                # two markets are never alike
    cheaper_empty = replace(flat, code="RR-2", price=8_800, furnishing="unfurnished")
    assert similarity(flat, cheaper_empty) == pytest.approx(0.85)
    other_use = replace(plot, code="MG-2", land_use="commercial")
    same_use = replace(plot, code="MG-3", price=6_300_000)
    assert similarity(plot, same_use) > similarity(plot, other_use)
    assert plot.price_per_m2 == pytest.approx(50_000) and replace(plot, price=None).price_per_m2 is None


def test_a_profile_seen_from_one_market() -> None:
    p = Profile(signals=(Signal("RR-1", 2), Signal("A-1", 1)), liked=(Liked("RR-1", "حفظتها"), Liked("A-1", "عجبتك")),
                positives=frozenset({"RR-1", "A-1"}), stated={PreferenceField.UNIT_TYPE: "duplex"})
    rent = p.within({"RR-1", "RR-2"}, RENT)
    assert [s.code for s in rent.signals] == ["RR-1"] and [like.code for like in rent.liked] == ["RR-1"]
    assert rent.positives == {"RR-1"} and rent.stated == p.stated and rent.filters == ()
