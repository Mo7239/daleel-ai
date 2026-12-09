"""The ML lead score (batch L1): a snapshot never sees its future; a viewing is what was known of it then; the market
is the same for the same seed and behaves like one; the bands keep to their share and their floor; the reasons are
Arabic and about what the customer did; and a small market trains a model that beats the hot-lead rule, saved and
loaded back the same — and refused if its features are not today's."""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from daleel.domain.enums import BookingStatus, InteractionKind, LeadBand, PreferenceField
from daleel.ml.lead_score.features import FEATURES, Featurizer
from daleel.ml.lead_score.history import ChatTurn, LeadHistory, Pref, Purchase, ToolUse, Touch, Viewing
from daleel.ml.lead_score.model import Bands, LeadScoreModel
from daleel.ml.lead_score.reasons import reasons
from daleel.ml.lead_score.shelf import Shelf, ShelfUnit
from daleel.ml.lead_score.simulate import Simulator, demo_units
from daleel.ml.lead_score.train import train

T0 = datetime(2026, 3, 1, 9, tzinfo=UTC)
DAY = timedelta(days=1)
BANDS = Bands(hot_share=0.10, hot_min=0.15, warm_share=0.30, warm_min=0.05)


def shelf() -> Shelf:
    return Shelf([ShelfUnit("A-1", "apartment_3br", 8_000_000, T0 - 30 * DAY),
                  ShelfUnit("A-2", "apartment_3br", 9_500_000, T0 - 30 * DAY, gone_at=T0 + 2 * DAY),
                  ShelfUnit("A-3", "apartment_2br", 5_000_000, T0 - 30 * DAY)])


def salma() -> LeadHistory:
    h = LeadHistory("L-1", T0 - 20 * DAY)
    for d in (1, 2, 4):                                           # the same unit three times in a week
        h.touches.append(Touch(T0 - d * DAY, InteractionKind.CLICK, "A-1"))
        h.touches.append(Touch(T0 - d * DAY, InteractionKind.DWELL, "A-1", 120.0))
    h.touches.append(Touch(T0 - 3 * DAY, InteractionKind.FAVORITE, "A-1"))
    h.chats += [ChatTurn(T0 - 2 * DAY, "c1"), ChatTurn(T0 - 2 * DAY, "c1", voice=True)]
    h.tools.append(ToolUse(T0 - 2 * DAY, "get_payment_plans"))
    h.prefs += [Pref(T0 - 2 * DAY, PreferenceField.BUDGET_TOTAL, "9000000"),
                Pref(T0 - 2 * DAY, PreferenceField.UNIT_TYPE, "apartment_3br"),
                Pref(T0 - 2 * DAY, PreferenceField.PURCHASE_TIMELINE, "2")]
    h.viewings.append(Viewing(T0 - 1 * DAY, T0 + 2 * DAY, BookingStatus.COMPLETED,
                              marked_at=T0 + 2 * DAY + timedelta(hours=1)))
    return h


def value(row: np.ndarray, name: str) -> float:
    return float(row[FEATURES.index(name)])


def test_a_snapshot_sees_only_its_past() -> None:
    h = salma()
    feat = Featurizer(shelf())
    now = feat.row(h, T0)
    assert value(now.values, "top_unit_views_14") == 3
    assert value(now.values, "dwell_minutes_30") == 6
    assert value(now.values, "voice_messages_30") == 1
    assert value(now.values, "units_fitting") == 1                 # A-1 (8M) fits 9M; A-2 is over; A-3 is not a 3br
    assert value(now.values, "viewings_upcoming") == 1             # attended later: not known yet at T0
    assert value(now.values, "viewings_attended") == 0
    assert now.rule == 5                                           # budget, viewing, plans, buying soon, active

    # the future changes nothing at T0 …
    h.touches.append(Touch(T0 + DAY, InteractionKind.SHARE, "A-1"))
    h.purchases.append(Purchase(T0 + 5 * DAY, "A-1", sold=True))
    again = feat.row(h, T0)
    assert np.array_equal(np.nan_to_num(again.values, nan=-9), np.nan_to_num(now.values, nan=-9))
    # … but is seen once it has happened
    later = feat.row(h, T0 + 4 * DAY)
    assert value(later.values, "viewings_attended") == 1 and value(later.values, "shares_30") == 1
    assert value(later.values, "days_since_attended") == pytest.approx(4 - 2 - 1 / 24, abs=0.01)


def test_unknown_is_nan_never_a_guess() -> None:
    h = LeadHistory("L-2", T0 - DAY)
    row = Featurizer(shelf()).row(h, T0).values
    for name in ("days_since_active", "timeline_months", "investor", "units_fitting", "cheapest_gap",
                 "days_since_attended", "hours_to_claim"):
        assert math.isnan(value(row, name)), name
    assert value(row, "budget_stated") == 0


def test_the_same_seed_makes_the_same_market_and_it_behaves_like_one() -> None:
    a = Simulator(demo_units(), seed=3).run(customers=1500, days=120)
    b = Simulator(demo_units(), seed=3).run(customers=1500, days=120)
    assert [len(x.touches) for x in a.leads] == [len(x.touches) for x in b.leads]
    buyers = [x for x in a.leads if x.purchases]
    assert 0.02 < len(buyers) / len(a.leads) < 0.12                 # few buy
    browsers = [x for x in a.leads if a.hidden[x.lead].segment == "browser"]
    assert sum(1 for x in browsers if x.purchases) <= len(browsers) * 0.01   # browsers look, rarely buy
    sold = [p.unit for x in buyers for p in x.purchases]
    assert len(sold) == len(set(sold))                             # a unit is bought once


def test_the_bands_keep_to_their_share_and_their_floor() -> None:
    probs = np.array([0.40, 0.30, 0.12, 0.10, 0.08, 0.06, 0.04, 0.03, 0.02, 0.01])
    assert BANDS.assign(probs) == [LeadBand.HOT, LeadBand.WARM, LeadBand.WARM, LeadBand.COLD, LeadBand.COLD,
                                   LeadBand.COLD, LeadBand.COLD, LeadBand.COLD, LeadBand.COLD, LeadBand.COLD]
    weak = np.array([0.09, 0.08, 0.07, 0.06, 0.05, 0.04, 0.03, 0.02, 0.01, 0.01])
    assert LeadBand.HOT not in BANDS.assign(weak)                  # the best of a weak week is not "hot"


def test_reasons_are_arabic_and_about_what_they_did() -> None:
    row = Featurizer(shelf()).row(salma(), T0).values
    contrib = np.zeros(len(FEATURES))
    contrib[FEATURES.index("top_unit_views_14")] = 0.9
    contrib[FEATURES.index("asked_plans_30")] = 0.5
    contrib[FEATURES.index("viewings_upcoming")] = 0.4
    contrib[FEATURES.index("investor")] = -0.6                     # NaN: never a reason
    contrib[FEATURES.index("filters_30")] = -0.2                   # she used no filters: "still filtering" is untrue
    contrib[FEATURES.index("shares_30")] = 0.7                     # she shared nothing: "shared units" is untrue
    contrib[FEATURES.index("days_since_signup")] = -0.3            # 20 days: "joined long ago" is untrue
    contrib[FEATURES.index("viewings_booked")] = 0.2
    up, down = reasons(row, contrib)
    assert up == ["رجع لنفس الوحدة 3 مرات في أسبوعين", "سأل عن خطط السداد", "عنده معاينة جاية"]
    assert down == []
    contrib[FEATURES.index("top_unit_views_14")] = 0.1
    assert reasons(row, contrib)[0] == ["سأل عن خطط السداد", "عنده معاينة جاية", "حجز معاينة"]


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_a_small_market_trains_a_model_that_beats_the_rule(tmp_path: Path) -> None:
    market = Simulator(demo_units(), seed=5).run(customers=4000, days=270)
    result = train(market, bands=BANDS, version="ls-test")
    t = result.report["metrics"]["test"]
    assert t["model"]["roc_auc"] > t["rule"]["roc_auc"] + 0.1
    assert t["model"]["pr_auc"] > t["rule"]["pr_auc"]
    assert result.report["features_fingerprint"] and "## النتايج على الاختبار" in result.report_md

    folder = result.model.save(tmp_path / "ls-test", result.report_md)
    loaded = LeadScoreModel.load(folder)
    X = result.datasets["test"].X[:200]
    assert np.allclose(loaded.probability(X), result.model.probability(X))
    scored = loaded.score(X)
    assert all(0 <= s.probability <= 1 for s in scored)
    assert {s.band for s in scored} <= {LeadBand.HOT, LeadBand.WARM, LeadBand.COLD}
    assert any(s.reasons_for for s in scored)

    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    meta["features"] = meta["features"][:-1]                       # trained on other features
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ValueError, match="other features"):
        LeadScoreModel.load(folder)
