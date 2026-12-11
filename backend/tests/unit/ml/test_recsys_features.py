"""From the site's records to the ranker's groups (phase 2, file 2): only the past makes a feature, the labels come
from the next week only, groups hold what they should, and phase 1's hybrid is inside as features."""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest

from daleel.core.config import RecoSettings
from daleel.domain.enums import FeedbackReason, InteractionKind, Market, PreferenceField, UnitFeedback
from daleel.ml.recsys.features import (
    FEATURES,
    Act,
    F,
    Featurizer,
    History,
    Splits,
    build,
    crowd_at,
    from_sim,
    labels_at,
    snapshot_times,
    state_at,
)
from daleel.ml.recsys.simulate import Simulator, SimWorld

CFG = RecoSettings()


@pytest.fixture(scope="module")
def world() -> SimWorld:
    return Simulator(seed=11, customers=500, days=91).run()


@pytest.fixture(scope="module")
def splits(world: SimWorld) -> Splits:
    return build(world, tune_from=56, test_from=77, test_groups=60)


def test_snapshots_never_label_into_the_next_split() -> None:
    times = snapshot_times(182, 119, 147)
    assert times["train"][0] == 14 and max(times["train"]) + 7 <= 119
    assert min(times["tune"]) >= 119 and max(times["tune"]) + 7 <= 147
    assert min(times["test"]) >= 147 and max(times["test"]) + 7 <= 182


def test_labels_are_graded_from_the_next_week_only() -> None:
    h = History(acts=[Act(9.0, InteractionKind.CLICK, "A-1"), Act(11.0, InteractionKind.CLICK, "A-2"),
                      Act(11.1, InteractionKind.DWELL, "A-2", 75.0), Act(12.0, InteractionKind.CLICK, "A-3"),
                      Act(12.1, InteractionKind.DWELL, "A-3", 20.0), Act(18.0, InteractionKind.CLICK, "A-4")],
                favorites=[(13.0, "A-5")], bookings=[(14.0, "A-3")],
                chat=[(15.0, "RH-1", UnitFeedback.LIKED, FeedbackReason.NONE)])
    assert labels_at(h, 10.0) == {"A-2": 2, "A-3": 4, "A-5": 3, "RH-1": 3}      # A-1 before, A-4 after the week


def test_a_feature_sees_only_the_past(world: SimWorld) -> None:
    shelf, histories = from_sim(world)
    feat = Featurizer(shelf, CFG)
    h = max(histories.values(), key=lambda x: len(x.acts))
    t = float(np.median([a.t for a in h.acts]))
    crowd = crowd_at(histories.values(), t, CFG)
    codes = shelf.available(t)[:40]
    before = feat.rows(state_at(h, t, feat.markets, CFG), crowd, codes, t)
    future = History(acts=[*h.acts, Act(t + 1, InteractionKind.CLICK, codes[0]),
                           Act(t + 2, InteractionKind.SEARCH, market=Market.LAND)],
                     seen=[*h.seen, (t + 1, codes[0])],
                     stated=[*h.stated, (t + 3, PreferenceField.UNIT_TYPE, "duplex")],
                     chat=h.chat, favorites=[*h.favorites, (t + 1, codes[1])], bookings=h.bookings)
    after = feat.rows(state_at(future, t, feat.markets, CFG), crowd, codes, t)
    assert np.array_equal(np.nan_to_num(before, nan=-7), np.nan_to_num(after, nan=-7))


def test_the_state_follows_phase_one(world: SimWorld) -> None:
    shelf, _ = from_sim(world)
    markets = {c: it.market for c, it in shelf.items.items()}
    rent = next(c for c, m in markets.items() if m is Market.RENT)
    h = History(acts=[Act(1.0, InteractionKind.CLICK, rent), Act(1.0, InteractionKind.VIEW, rent),
                      Act(2.0, InteractionKind.CLICK, rent), Act(3.0, InteractionKind.SEARCH, market=Market.LAND)],
                chat=[(3.5, "A-001", UnitFeedback.REJECTED, FeedbackReason.PRICE)],
                stated=[(0.5, PreferenceField.BUDGET_TOTAL, "6000000")])
    s = state_at(h, 4.0, markets, CFG)
    assert s.opened == {rent: 2} and rent in s.profile.positives                  # opened twice: a positive
    assert s.profile.rejected == {"A-001": FeedbackReason.PRICE} and s.searched == {Market.LAND}
    fade = [0.5 ** (age / 7) for age in (3, 2, 1)]                              # the market mix's half-life
    land = 4 * fade[2]                                                           # the search weighs 4
    assert s.shares[Market.LAND] == pytest.approx(land / (land + 2 * fade[0] + fade[1]))
    assert s.profile.stated == {PreferenceField.BUDGET_TOTAL: "6000000"}


def test_the_groups(world: SimWorld, splits: Splits) -> None:
    for name in ("train", "tune", "test"):
        sp = getattr(splits, name)
        assert sp.X.shape == (len(sp.y), len(FEATURES)) and sp.group.sum() == len(sp.y) == len(sp.codes)
        for a, b in sp.bounds():
            assert (sp.y[a:b] > 0).any()                                         # something to rank in every group
            assert len(set(sp.t[a:b].tolist())) == 1 and len(set(sp.customer[a:b].tolist())) == 1
    train_sizes = splits.train.group
    assert train_sizes.max() <= 60 and train_sizes.mean() > 25                    # positives + 20 + 30 at most
    shelf, _ = from_sim(world)
    a, b = splits.test.bounds()[0]
    t = float(splits.test.t[a])
    assert b - a >= len(shelf.available(t)) - 10                                  # the whole shelf (but rejected)
    assert splits.test.groups == 60 and np.isfinite(splits.test.truth).all()


def test_phase_one_is_inside(splits: Splits) -> None:
    X = splits.train.X
    rule = X[:, F["rule_score"]]
    assert np.isfinite(rule).all() and rule.min() >= 0 and rule.max() <= 100
    assert np.isfinite(X[:, F["rule_popular"]]).mean() > 0.9                      # popularity: known for almost all
    share = X[:, F["mkt_share"]]
    assert share.min() >= 0 and share.max() <= 1
    assert set(np.unique(X[:, F["is_rent"]])) <= {0.0, 1.0}
    y = splits.train.y
    assert X[y > 0, F["mkt_share"]].mean() > X[y == 0, F["mkt_share"]].mean()    # they engage with their market


def test_the_simulator_and_its_world_together(world: SimWorld) -> None:
    shelf, histories = from_sim(world)
    assert len(shelf.items) == len(world.catalog.units)
    some = next(iter(histories.values()))
    assert all(a.t <= b.t for a, b in zip(some.acts, some.acts[1:], strict=False))
    assert not math.isinf(shelf.listed[next(iter(shelf.items))])
    assert replace(Act(1.0, InteractionKind.CLICK, "A-1"), t=2.0).t == 2.0
