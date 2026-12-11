"""The synthetic site for the recommender (phase 2, file 1): the same seed makes the same site, the records hang
together the way the real site's do, and the hidden journeys show in what customers open."""
from __future__ import annotations

from collections import Counter

import numpy as np
import pytest

from daleel.domain.enums import InteractionKind, Market, UnitFeedback
from daleel.ml.recsys.simulate import KINDS, MARKETS, Simulator, SimWorld

K = {kind: i for i, kind in enumerate(KINDS)}


@pytest.fixture(scope="module")
def world() -> SimWorld:
    return Simulator(seed=3, customers=600, days=90).run()


def test_the_same_seed_makes_the_same_site(world: SimWorld) -> None:
    again = Simulator(seed=3, customers=600, days=90).run()
    assert again.events.arrays()["t"].tolist() == world.events.arrays()["t"].tolist()
    assert [c.story for c in again.customers] == [c.story for c in world.customers]
    other = Simulator(seed=4, customers=600, days=90).run()
    assert len(other.events) != len(world.events)


def test_the_catalog_looks_like_daleels(world: SimWorld) -> None:
    units = world.catalog.units
    assert Counter(u.market for u in units) == {Market.SALE: 540, Market.RENT: 225, Market.LAND: 135}
    assert len({u.code for u in units}) == len(units)
    rents = [u.price for u in units if u.market is Market.RENT]
    assert min(rents) > 5_000 and max(rents) < 25_000                        # a month's rent
    plots = [u for u in units if u.market is Market.LAND]
    assert all(u.land_use and u.utilities and u.furnishing is None for u in plots)
    assert sum(u.listed_day == 0 for u in units) / len(units) == pytest.approx(2 / 3, abs=0.05)


def test_the_records_hang_together(world: SimWorld) -> None:
    e = world.events.arrays()
    kind, unit, t = e["kind"], e["unit"], e["t"]
    clicks = kind == K[InteractionKind.CLICK]
    assert (kind == K[InteractionKind.VIEW]).sum() == clicks.sum() == (kind == K[InteractionKind.DWELL]).sum()
    assert 0.08 < clicks.sum() / (kind == K[InteractionKind.IMPRESSION]).sum() < 0.35
    cat = world.catalog
    opened = unit[clicks]
    assert (cat.listed[opened] <= t[clicks]).all() and (cat.gone[opened] > t[clicks]).all()   # on the shelf
    search = kind == K[InteractionKind.SEARCH]
    assert (unit[search] == -1).all() and (e["market"][search] >= 0).all()
    dwell = e["value"][kind == K[InteractionKind.DWELL]]
    assert dwell.min() >= 2 and dwell.max() <= 900
    seen = {(c, u) for c, u, k in zip(e["customer"], unit, kind, strict=True) if k == K[InteractionKind.IMPRESSION]}
    assert all((c, u) in seen for c, u in zip(e["customer"][clicks], opened, strict=True))   # opened = seen


def test_a_rejected_unit_is_never_opened_after(world: SimWorld) -> None:
    e = world.events.arrays()
    clicks = e["kind"] == K[InteractionKind.CLICK]
    for r in (x for x in world.chat if x.feedback is UnitFeedback.REJECTED):
        later = clicks & (e["customer"] == r.customer) & (e["unit"] == r.unit) & (e["t"] > r.t)
        assert not later.any()


def test_hidden_journeys_show_in_what_they_open() -> None:
    w = Simulator(seed=5, customers=1_500, days=182).run()
    e = w.events.arrays()
    clicks = e["kind"] == K[InteractionKind.CLICK]
    markets = w.catalog.market[e["unit"][clicks]]
    who, when = e["customer"][clicks], e["t"][clicks]
    rent, sale = MARKETS.index(Market.RENT), MARKETS.index(Market.SALE)
    before = after = np.zeros(3)
    for c, cust in enumerate(w.customers):
        if cust.story != "rent→sale" or cust.settled:
            continue
        switch = cust.legs[1].day
        mine = who == c
        before = before + np.bincount(markets[mine & (when < switch)], minlength=3)
        after = after + np.bincount(markets[mine & (when >= switch + 7)], minlength=3)
    assert before[rent] / before.sum() > 0.95                                # renting first …
    assert after[sale] / after.sum() > 0.6                                   # … then mostly buying
    utility = w.utility(0, np.arange(len(w.catalog.units)), 30.0)
    assert utility.shape == (len(w.catalog.units),) and np.isfinite(utility).all()


def test_the_report_and_a_timeline(world: SimWorld) -> None:
    report = world.report()
    assert "600 customers" in report and "opens by month" in report
    c = next(i for i, x in enumerate(world.customers) if x.chatty)
    lines = world.timeline(c)
    assert lines[0].startswith(world.customers[c].code) and "hidden taste" in lines[-1 if len(lines) < 4 else 2]
