"""The recommender's pure arithmetic (batch R1): each component, the penalties, the diversity re-rank, the reasons —
and the simulator's plan (same seed → same customers; each persona behaves like itself)."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from scripts.simulate_customers import PERSONAS, fit, plan

from daleel.core.config import RecoSettings
from daleel.domain.enums import FeedbackReason, InteractionKind, PreferenceField, UnitFeedback
from daleel.services.recommender import (
    EMPTY,
    FilterUse,
    Item,
    Liked,
    Profile,
    Scored,
    Shared,
    Signal,
    cooccurrence,
    decay,
    implicit_fit,
    penalty,
    popularity,
    rank,
    score,
    similarity,
    stated_fit,
    under_budget,
)

CFG = RecoSettings()
NOW = datetime(2026, 11, 25, 12, tzinfo=UTC)


def unit(code: str, unit_type: str = "apartment_3br", price: int | None = 8_000_000, *, area: float = 150,
         garden: bool = False, floor: int = 2, view: str = "garden", phase: str = "P1", ready: bool = False) -> Item:
    type_ar = {"apartment_2br": "شقة غرفتين", "apartment_3br": "شقة 3 غرف", "duplex": "دوبلكس",
               "townhouse": "تاون هاوس"}[unit_type]
    return Item(code=code, unit_type=unit_type, type_ar=type_ar, bedrooms=3, price=price, area=area, garden=garden,
                floor=floor, view=view, finishing="fully_finished", phase=phase, ready=ready,
                delivery=date(2027, 6, 1) if not ready else date(2025, 1, 1))


CATALOG = {u.code: u for u in [
    unit("A-1", "apartment_2br", 5_000_000, area=110),
    unit("A-2", "apartment_2br", 5_400_000, area=115, floor=6),
    unit("B-1", "apartment_3br", 8_000_000, garden=True, floor=0),
    unit("B-2", "apartment_3br", 8_300_000, floor=3),
    unit("B-3", "apartment_3br", 9_900_000, floor=4, phase="P2"),
    unit("D-1", "duplex", 12_000_000, area=240, view="pool"),
    unit("T-1", "townhouse", 13_000_000, area=260, garden=True, ready=True),
    unit("T-2", "townhouse", None, area=270, garden=True),
]}


# ------------------------------------------------------------------------------------------------ stated
def test_stated_fit_weighs_budget_and_type_most() -> None:
    prefs = {PreferenceField.BUDGET_TOTAL: "8500000", PreferenceField.UNIT_TYPE: "apartment_3br"}
    got = stated_fit(CATALOG["B-1"], prefs, CFG.budget_slack)
    assert got == (1.0, PreferenceField.BUDGET_TOTAL)
    over = stated_fit(CATALOG["B-3"], prefs | {PreferenceField.BUDGET_TOTAL: "9500000"}, CFG.budget_slack)
    assert over is not None and round(over[0], 6) == 0.8 and over[1] is PreferenceField.UNIT_TYPE   # 4% over: 0.6
    assert stated_fit(CATALOG["B-3"], prefs, CFG.budget_slack) == (0.5, PreferenceField.UNIT_TYPE)   # 16% over
    wrong = stated_fit(CATALOG["A-1"], prefs, CFG.budget_slack)          # cheap but not what they asked for
    assert wrong is not None and wrong[0] == 0.5
    assert stated_fit(CATALOG["B-1"], {}, CFG.budget_slack) is None      # nothing said → no component
    assert stated_fit(CATALOG["B-1"], {PreferenceField.PURPOSE: "living"}, CFG.budget_slack) is None


def test_a_price_that_may_not_be_said_is_half_a_match() -> None:
    got = stated_fit(CATALOG["T-2"], {PreferenceField.BUDGET_TOTAL: "15000000"}, CFG.budget_slack)
    assert got == (0.5, None)


# ------------------------------------------------------------------------------------------------ behaviour
def test_implicit_fit_follows_what_they_open_and_filter() -> None:
    assert implicit_fit(CATALOG["A-1"], Profile(signals=(Signal("A-2", 0.3),)), CATALOG) is None   # a stray click
    likes_2br = Profile(signals=(Signal("A-2", 3.0), Signal("A-1", 2.0)))
    near = implicit_fit(CATALOG["A-1"], likes_2br, CATALOG)
    far = implicit_fit(CATALOG["D-1"], likes_2br, CATALOG)
    assert near is not None and far is not None and near > 0.8 > far
    filters = Profile(filters=(FilterUse(weight=2.0, unit_types=("townhouse",), price_max=14_000_000, garden=True),))
    town = implicit_fit(CATALOG["T-1"], filters, CATALOG)
    flat = implicit_fit(CATALOG["A-1"], filters, CATALOG)
    assert town is not None and flat is not None and town > flat


def test_similarity_is_one_for_twins_and_low_across_types() -> None:
    assert similarity(CATALOG["B-1"], CATALOG["B-1"]) == 1.0
    assert similarity(CATALOG["B-1"], CATALOG["B-2"]) > 0.75
    assert similarity(CATALOG["A-1"], CATALOG["T-1"]) < 0.3
    assert similarity(CATALOG["T-2"], CATALOG["T-1"]) > 0.6          # no price on one side: neutral, not zero


def test_cooccurrence_needs_two_shared_customers_and_is_cosine() -> None:
    baskets = [frozenset({"A-1", "A-2"}), frozenset({"A-1", "A-2", "B-1"}), frozenset({"A-1", "B-1"}),
               frozenset({"T-1"})]
    co = cooccurrence(baskets)
    assert co["A-1"]["A-2"] == co["A-2"]["A-1"] == round(2 / (3 * 2) ** 0.5, 4)
    assert co["A-1"]["B-1"] == round(2 / (3 * 2) ** 0.5, 4)
    assert "B-1" not in co.get("A-2", {})                              # wanted together once: chance
    assert "T-1" not in co


def test_popularity_and_decay() -> None:
    assert popularity({"A-1": 10.0, "B-1": 5.0}) == {"A-1": 1.0, "B-1": 0.5}
    assert popularity({}) == {}
    assert decay(14, 14) == 0.5 and decay(0, 14) == 1.0 and decay(-3, 14) == 1.0


# ------------------------------------------------------------------------------------------------ penalties
def test_a_rejection_reason_lowers_units_that_share_it() -> None:
    too_pricey = {"B-2": FeedbackReason.PRICE}
    assert penalty(CATALOG["B-3"], too_pricey, CATALOG) == 0.7         # dearer than the one rejected for price
    assert penalty(CATALOG["A-1"], too_pricey, CATALOG) == 1.0         # cheaper: untouched
    assert penalty(CATALOG["B-2"], {"D-1": FeedbackReason.VIEW}, CATALOG) == 1.0
    assert penalty(CATALOG["T-1"], {"T-2": FeedbackReason.FLOOR}, CATALOG) == 0.8   # both on the ground floor
    assert penalty(CATALOG["B-1"], {"B-2": FeedbackReason.OTHER}, CATALOG) == 1.0   # nothing to learn from


# ------------------------------------------------------------------------------------------------ the score
def test_score_weights_redistribute_when_a_component_is_missing() -> None:
    prefs = Profile(stated={PreferenceField.BUDGET_TOTAL: "8500000", PreferenceField.UNIT_TYPE: "apartment_3br"})
    s = score(CATALOG["B-1"], prefs, Shared(), CATALOG, CFG)
    assert set(s.parts) == {"stated"} and s.score == 100              # only stated → it carries all the weight
    assert s.reasons[0] == "شقة 3 غرف في حدود ميزانيتك"
    assert score(CATALOG["B-1"], EMPTY, Shared(), CATALOG, CFG).score == 0
    hot = Shared(popular={"B-1": 1.0})
    guest = score(CATALOG["B-1"], EMPTY, hot, CATALOG, CFG)
    assert guest.score == 100 and guest.reasons == ("من الأكتر مشاهدة الأسبوع ده",)


def test_reasons_name_the_unit_it_resembles_and_ready_units_say_so() -> None:
    profile = Profile(liked=(Liked("B-1", "حفظتها"),), signals=(Signal("B-1", 3.0),), positives=frozenset({"B-1"}))
    s = score(CATALOG["B-2"], profile, Shared(), CATALOG, CFG)
    assert "شبه B-1 اللي حفظتها" in s.reasons
    ready = score(CATALOG["T-1"], Profile(stated={PreferenceField.UNIT_TYPE: "townhouse"}), Shared(), CATALOG, CFG)
    assert ready.reasons == ("تاون هاوس زي ما طلبت", "جاهزة للاستلام")


def test_under_budget_rounds_the_gap() -> None:
    assert under_budget(CATALOG["A-1"], 5_650_000) == "أقل من ميزانيتك بـ 600 ألف"
    assert under_budget(CATALOG["A-1"], 7_400_000) == "أقل من ميزانيتك بـ 2.4 مليون"
    assert under_budget(CATALOG["A-1"], 5_050_000) == "في حدود ميزانيتك (5 مليون)"


def test_rank_spreads_near_twins_apart() -> None:
    twins = [Scored(code=c, score=90 - i, reasons=(), parts={}) for i, c in enumerate(["B-1", "B-2", "B-3"])]
    other = [Scored(code="A-1", score=85, reasons=(), parts={})]
    flats = {**CATALOG, "B-2": replace(CATALOG["B-2"], floor=0), "B-3": replace(CATALOG["B-3"], floor=0, phase="P1")}
    order = [s.code for s in rank(twins + other, flats, 4)]
    assert order[:2] == ["B-1", "A-1"]                                 # the 3rd near-twin waits its turn
    assert [s.code for s in rank(twins + other, flats, 2)] == ["B-1", "A-1"]
    assert rank([], flats, 5) == []


# ------------------------------------------------------------------------------------------------ the simulator
def test_the_same_seed_makes_the_same_customers() -> None:
    items = list(CATALOG.values())
    a = plan(items, customers=40, days=30, seed=3, now=NOW)
    b = plan(items, customers=40, days=30, seed=3, now=NOW)
    assert [(s.id, s.email, len(s.events)) for s in a] == [(s.id, s.email, len(s.events)) for s in b]
    assert plan(items, customers=40, days=30, seed=4, now=NOW)[0].id != a[0].id
    assert plan([], customers=5, days=30, seed=3, now=NOW) == []


def test_simulated_customers_behave_like_their_persona() -> None:
    items = list(CATALOG.values())
    sims = plan(items, customers=200, days=30, seed=5, now=NOW)
    assert set(Counter(s.persona for s in sims)) == {p.key for p in PERSONAS}
    for s in sims:
        assert all(NOW - timedelta(days=31) <= e.at <= NOW + timedelta(hours=2) for e in s.events)
        assert all(e.kind is not InteractionKind.FILTER or e.code is None for e in s.events)
        assert all(fb is UnitFeedback.LIKED for c, (fb, _, _) in s.feedback.items() if c in s.favorites)
        assert s.email.endswith("@synthetic.daleel.invalid")
    hearts = Counter((s.persona, CATALOG[c].unit_type) for s in sims for c in s.favorites)
    opened = Counter((s.persona, CATALOG[e.code].unit_type) for s in sims for e in s.events
                     if e.kind is InteractionKind.CLICK and e.code)
    assert opened[("investor", "apartment_2br")] > 2 * opened[("investor", "townhouse")]
    assert hearts[("luxury", "duplex")] + hearts[("luxury", "townhouse")] > hearts[("luxury", "apartment_2br")]
    family = next(p for p in PERSONAS if p.key == "family")
    assert fit(CATALOG["B-1"], family, family.types, 9_000_000) > fit(CATALOG["A-2"], family, family.types, 9_000_000)
