"""A lead's history at one moment → the model's numbers (batch L1).

Only what was known at that moment is used (everything is looked up by time), so a snapshot taken a month before a
purchase cannot peek at it. NaN means "not known" (no budget stated, never attended a viewing): the model learns
what an unknown means, it is never filled with a guess. No name, phone, age or anything personal: the score is about
what a customer did, not who they are.

The hot-lead rule's signals (services/hot_lead.py, HL-2026-07) are counted here too, from the same history: the
rule is the baseline the model has to beat.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from daleel.domain.enums import BookingStatus, HandoffReason, InteractionKind, PreferenceField

from .history import LeadHistory
from .shelf import Shelf

DAY = timedelta(days=1)
PRICE_TOOLS = frozenset({"get_unit_price", "get_unit_fees"})
PLAN_TOOLS = frozenset({"get_payment_plans"})
SEEN = (InteractionKind.VIEW, InteractionKind.CLICK)
BUDGET_FIELDS = (PreferenceField.BUDGET_TOTAL, PreferenceField.DOWN_PAYMENT_MAX)
RULE_TIMELINE_MONTHS = 3                    # CrmSettings.hot_lead_timeline_months
RULE_RECENT = timedelta(hours=48)           # CrmSettings.hot_lead_recent_hours

# the model's inputs, in order (the trained model keeps this list and refuses a different one)
FEATURES: tuple[str, ...] = (
    "days_since_signup",
    "days_since_active",          # the last thing they did on the site or in the chat
    "active_days_7",
    "active_days_30",
    "views_7",
    "views_30",
    "views_trend",                # this week against a quarter of the month: rising above 1
    "units_seen_30",
    "top_unit_views_14",          # the most times one unit was opened in two weeks
    "dwell_minutes_30",
    "favorites_30",
    "favorites_kept",             # hearts still on
    "shares_30",
    "ask_daleel_30",
    "filters_30",
    "chat_messages_7",
    "chat_messages_30",
    "conversations_30",
    "voice_messages_30",
    "asked_plans_30",
    "asked_price_30",
    "budget_stated",
    "timeline_months",
    "investor",                   # purpose: 1 investment, 0 to live in, NaN not said
    "prefs_known",
    "units_fitting",              # available units of their type within their budget (NaN: no budget said)
    "cheapest_gap",               # the cheapest such unit against the budget (-0.2 = 20% under)
    "viewings_booked",
    "viewings_upcoming",
    "viewings_attended",
    "viewings_no_show",
    "viewings_cancelled",
    "days_since_attended",
    "requests_30",
    "asked_discount",
    "hours_to_claim",             # how long the team took to take their last request (NaN: none, or not yet)
    "waiting_request",            # a request the team has not taken yet
    "offers_opened_30",
    "offers_ignored_30",
)

RULE_SIGNALS = ("budget_stated", "viewing_booked", "asked_payment_plans", "buying_soon", "recently_active")


@dataclass(frozen=True, slots=True)
class Row:
    values: np.ndarray            # float64, len(FEATURES)
    rule: int                     # the hot-lead rule's signals at that moment (0–5)


class _Index:
    """One lead's history, sorted, with the times of each kind ready for bisecting."""

    def __init__(self, h: LeadHistory) -> None:
        h.sort()
        self.h = h
        self.touch_t = [r.at.timestamp() for r in h.touches]
        self.seen = [(r.at.timestamp(), r.unit) for r in h.touches if r.kind in SEEN]
        self.seen_t = [t for t, _ in self.seen]
        by: dict[InteractionKind, list[tuple[float, float]]] = {}
        for r in h.touches:
            by.setdefault(r.kind, []).append((r.at.timestamp(), r.value or 0.0))
        self.kind_t = {k: [t for t, _ in v] for k, v in by.items()}
        self.kind_v = {k: np.cumsum([0.0] + [x for _, x in v]) for k, v in by.items()}
        self.chat_t = [r.at.timestamp() for r in h.chats]
        self.voice_t = [r.at.timestamp() for r in h.chats if r.voice]
        self.chat_conv = [(r.at.timestamp(), r.conversation) for r in h.chats]
        self.plan_t = [r.at.timestamp() for r in h.tools if r.tool in PLAN_TOOLS]
        self.price_t = [r.at.timestamp() for r in h.tools if r.tool in PRICE_TOOLS]
        # the day of every action, for "active days" and "last active"
        self.act_t = sorted(self.touch_t + self.chat_t)


def _count(times: list[float], t0: float, t1: float) -> int:
    return bisect_right(times, t1) - bisect_right(times, t0)


class Featurizer:
    """Turns histories into rows. One per shelf; `rows` takes many moments of one lead at once."""

    def __init__(self, shelf: Shelf) -> None:
        self.shelf = shelf

    def rows(self, history: LeadHistory, moments: list[datetime]) -> list[Row]:
        ix = _Index(history)
        return [self._row(ix, m) for m in moments]

    def row(self, history: LeadHistory, moment: datetime) -> Row:
        return self.rows(history, [moment])[0]

    # ------------------------------------------------------------------------------------------------ one moment
    def _row(self, ix: _Index, at: datetime) -> Row:
        h = ix.h
        t = at.timestamp()
        d = 86400.0
        w7, w14, w30 = t - 7 * d, t - 14 * d, t - 30 * d
        f: dict[str, float] = {}
        nan = math.nan

        f["days_since_signup"] = max(0.0, (t - h.signed_up_at.timestamp()) / d)
        k = bisect_right(ix.act_t, t)
        f["days_since_active"] = (t - ix.act_t[k - 1]) / d if k else nan
        days = {int(x // d) for x in ix.act_t[bisect_right(ix.act_t, w30):k]}
        f["active_days_30"] = float(len(days))
        f["active_days_7"] = float(sum(1 for x in days if x * d > w7 - d))

        f["views_7"] = float(_count(ix.seen_t, w7, t))
        f["views_30"] = float(_count(ix.seen_t, w30, t))
        f["views_trend"] = f["views_7"] / (f["views_30"] / 4 + 1)
        lo, hi = bisect_right(ix.seen_t, w30), bisect_right(ix.seen_t, t)
        f["units_seen_30"] = float(len({u for _, u in ix.seen[lo:hi] if u}))
        lo14 = bisect_right(ix.seen_t, w14)
        per_unit = Counter(u for _, u in ix.seen[lo14:hi] if u)
        f["top_unit_views_14"] = float(max(per_unit.values(), default=0))

        def kind_count(kind: InteractionKind, since: float) -> float:
            ts = ix.kind_t.get(kind, [])
            return float(_count(ts, since, t))

        dwell_t = ix.kind_t.get(InteractionKind.DWELL, [])
        if dwell_t:
            cum = ix.kind_v[InteractionKind.DWELL]
            f["dwell_minutes_30"] = float(cum[bisect_right(dwell_t, t)] - cum[bisect_right(dwell_t, w30)]) / 60
        else:
            f["dwell_minutes_30"] = 0.0
        f["favorites_30"] = kind_count(InteractionKind.FAVORITE, w30)
        f["favorites_kept"] = max(0.0, kind_count(InteractionKind.FAVORITE, -1)
                                  - kind_count(InteractionKind.UNFAVORITE, -1))
        f["shares_30"] = kind_count(InteractionKind.SHARE, w30)
        f["ask_daleel_30"] = kind_count(InteractionKind.ASK_DALEEL, w30)
        f["filters_30"] = kind_count(InteractionKind.FILTER, w30)

        f["chat_messages_7"] = float(_count(ix.chat_t, w7, t))
        f["chat_messages_30"] = float(_count(ix.chat_t, w30, t))
        lo, hi = bisect_right(ix.chat_t, w30), bisect_right(ix.chat_t, t)
        f["conversations_30"] = float(len({c for _, c in ix.chat_conv[lo:hi]}))
        f["voice_messages_30"] = float(_count(ix.voice_t, w30, t))
        f["asked_plans_30"] = float(_count(ix.plan_t, w30, t))
        f["asked_price_30"] = float(_count(ix.price_t, w30, t))

        # what they told Daleel, as known at t (the latest value of each field)
        prefs: dict[PreferenceField, str] = {}
        for p in h.prefs:
            if p.at.timestamp() > t:
                break
            prefs[p.field] = p.value
        budget = _number(prefs.get(PreferenceField.BUDGET_TOTAL))
        f["budget_stated"] = 1.0 if any(x in prefs for x in BUDGET_FIELDS) else 0.0
        f["timeline_months"] = _number(prefs.get(PreferenceField.PURCHASE_TIMELINE)) if (
            PreferenceField.PURCHASE_TIMELINE in prefs) else nan
        purpose = prefs.get(PreferenceField.PURPOSE)
        f["investor"] = nan if purpose is None else (1.0 if purpose == "investment" else 0.0)
        f["prefs_known"] = float(len(prefs))
        fits, gap = self.shelf.fitting(at, budget if budget == budget else None,
                                       prefs.get(PreferenceField.UNIT_TYPE))
        f["units_fitting"] = nan if fits < 0 else float(fits)
        f["cheapest_gap"] = nan if gap is None else gap

        # viewings, as the system knew them at t
        states = [(v, v.known_status(at)) for v in h.viewings if v.booked_at <= at]
        f["viewings_booked"] = float(len(states))
        f["viewings_upcoming"] = float(sum(1 for v, s in states if s is BookingStatus.BOOKED and v.slot_at > at))
        f["viewings_attended"] = float(sum(1 for _, s in states if s is BookingStatus.COMPLETED))
        f["viewings_no_show"] = float(sum(1 for _, s in states if s is BookingStatus.NO_SHOW))
        f["viewings_cancelled"] = float(sum(1 for _, s in states if s is BookingStatus.CANCELLED))
        attended = [v.marked_at for v, s in states if s is BookingStatus.COMPLETED and v.marked_at]
        f["days_since_attended"] = (t - max(attended).timestamp()) / d if attended else nan

        reqs = [r for r in h.requests if r.at <= at and r.reason is not HandoffReason.HOT_LEAD]
        f["requests_30"] = float(sum(1 for r in reqs if r.at.timestamp() > w30))
        f["asked_discount"] = 1.0 if any(r.reason is HandoffReason.DISCOUNT_REQUEST for r in reqs) else 0.0
        taken = [r for r in reqs if r.claimed_at is not None and r.claimed_at <= at]
        last = max(taken, key=lambda r: r.at, default=None)
        f["hours_to_claim"] = (last.claimed_at - last.at).total_seconds() / 3600 if last and last.claimed_at else nan
        f["waiting_request"] = 1.0 if any(r.claimed_at is None or r.claimed_at > at for r in reqs) else 0.0

        sent = [o for o in h.offers if w30 < o.sent_at.timestamp() <= t]
        opened = sum(1 for o in sent if o.clicked_at is not None and o.clicked_at <= at)
        f["offers_opened_30"] = float(opened)
        f["offers_ignored_30"] = float(len(sent) - opened)

        values = np.array([f[name] for name in FEATURES], dtype=np.float64)

        # the hot-lead rule's signals, from the same history (the baseline)
        rule = 0
        rule += f["budget_stated"] > 0
        rule += f["viewings_upcoming"] > 0
        rule += bisect_right(ix.plan_t, t) > 0
        timeline = f["timeline_months"]
        rule += timeline == timeline and timeline <= RULE_TIMELINE_MONTHS
        rule += k > 0 and t - ix.act_t[k - 1] <= RULE_RECENT.total_seconds()
        return Row(values=values, rule=int(rule))


def _number(v: str | None) -> float:
    if v is None:
        return math.nan
    try:
        return float(v)
    except ValueError:
        return math.nan


__all__ = ["FEATURES", "RULE_SIGNALS", "Featurizer", "Row"]
