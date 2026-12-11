"""From what a site keeps to what the ranker learns from (phase 2, file 2).

One shape for every source: a customer's `History` (events, filters, what they told Daleel, the units shown in the
chat, favorites, bookings, the cards they were shown) with times in days, and the `Shelf` (units as the recommender
sees them, with when each was listed and when it left). `from_sim` fills it from the simulator; the database will
fill the same records later — so the features can never drift between training and serving.

A SNAPSHOT is one customer at one moment t (every 7 days): only what happened before t is used.

    profile    the customer as phase 1 sees them (services/recommendations.py, the same weights and half-lives):
               stated preferences, behaviour signals, filters, liked units, rejections, co-occurrence starts
    mix        the markets they are after (services/interest.py: touches, searches and Daleel's shown units)
    features   for each candidate unit (FEATURES below): phase 1's five components and its score (the hybrid's
               parts, so the model learns their weights and how they interact), the unit's market and the
               customer's attention to it, its price against what they said and what they opened, their history
               with the unit (opened, stayed, saved, shown in the chat, scrolled past), the unit itself
    label      what they did with the unit in the next 7 days, graded: 4 a viewing booked · 3 saved / liked in the
               chat · 2 asked Daleel / stayed a minute or more · 1 opened · 0 nothing

A GROUP is one snapshot's candidates (LambdaRank ranks within it). Only snapshots with something to rank enter
(at least one unit with a label above 0: a week with no engagement teaches the ranker nothing).

    train / tune   the positives, up to 20 units shown in that week and passed over (the strongest negatives: seen,
                   not wanted), and 30 at random from the shelf — not hundreds of easy zeros
    test           EVERY unit on the shelf (but rejected ones): the ranking the site would really make
"""
from __future__ import annotations

import bisect
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np

from daleel.core.config import RecoSettings
from daleel.domain.enums import FeedbackReason, InteractionKind, Market, PreferenceField, UnitFeedback
from daleel.ml.recsys.simulate import KINDS, MARKETS, START, SimWorld
from daleel.services.interest import Touch, mix
from daleel.services.recommendations import (
    BOOKED_WEIGHT,
    DWELL_WEIGHT,
    FILTER_WEIGHT,
    KIND_WEIGHT,
    LIKED_WEIGHT,
    LONG_DWELL_S,
    POPULAR_BOOKING,
    POPULAR_WEIGHT,
    SEARCH_WEIGHT,
    SHORT_DWELL_WEIGHT,
    SHOWN_WEIGHT,
)
from daleel.services.recommender import (
    FilterUse,
    Item,
    Liked,
    Profile,
    Shared,
    Signal,
    cooccurrence,
    decay,
    popularity,
    score,
    similarity,
)

HORIZON = 7.0                      # days: the label's window
STEP = 7                           # days between snapshots
ACTIVE = 30.0                      # a customer is in a snapshot if they did something in the last 30 days
HARD_NEGATIVES, RANDOM_NEGATIVES = 20, 30

FEATURES: tuple[str, ...] = (
    # phase 1's hybrid, part by part (nan: the part has nothing to say for this customer)
    "rule_stated", "rule_implicit", "rule_similar", "rule_cooccur", "rule_popular", "rule_score",
    # the market
    "is_rent", "is_land", "mkt_share", "mkt_top", "mkt_searched_7d",
    # price and size against the customer
    "price_vs_budget", "price_vs_opened", "area_vs_opened", "sim_opened_max",
    # their history with this unit
    "opened_n", "days_since_opened", "dwell_max_s", "saved", "shown_chat", "liked_chat", "seen_n", "skipped_14d",
    # the unit
    "days_listed", "pop_7d", "ready", "garden",
    # the customer
    "active_days_7d", "opened_total", "days_since_first", "days_since_last",
)
F = {name: i for i, name in enumerate(FEATURES)}


# ---------------------------------------------------------------------------------------------------- the records
@dataclass(frozen=True, slots=True)
class Act:
    """One event: when (days), what, on which unit (None: a search or a filter), its value (dwell seconds), the
    market searched, the filters applied."""
    t: float
    kind: InteractionKind
    code: str | None = None
    value: float | None = None
    market: Market | None = None
    filters: Mapping[str, object] | None = None


@dataclass(slots=True)
class History:
    """Everything kept about one customer, oldest first. Times in days from the source's origin."""
    acts: list[Act] = field(default_factory=list)
    seen: list[tuple[float, str]] = field(default_factory=list)              # impressions: (t, code)
    stated: list[tuple[float, PreferenceField, str]] = field(default_factory=list)
    chat: list[tuple[float, str, UnitFeedback, FeedbackReason]] = field(default_factory=list)
    favorites: list[tuple[float, str]] = field(default_factory=list)
    bookings: list[tuple[float, str]] = field(default_factory=list)

    def first(self) -> float:
        return self.acts[0].t if self.acts else math.inf


@dataclass(slots=True)
class Shelf:
    """The units (as phase 1's Item), when each was listed and when it left the shelf (inf: still there)."""
    items: dict[str, Item]
    listed: dict[str, float]
    gone: dict[str, float]

    def available(self, t: float) -> list[str]:
        return [c for c in self.items if self.listed[c] <= t < self.gone[c]]


def from_sim(world: SimWorld) -> tuple[Shelf, dict[int, History]]:
    """The simulator's records as a Shelf and one History per customer (by their index)."""
    cat = world.catalog
    bedrooms = {"apartment_2br": 2, "apartment_3br": 3, "duplex": 4, "townhouse": 4}
    items = {u.code: Item(code=u.code, unit_type=u.unit_type, type_ar=u.unit_type,
                          bedrooms=bedrooms.get(u.unit_type, 0), price=u.price, area=u.area, garden=u.garden,
                          floor=u.floor, view=u.view, finishing=u.finishing, phase=u.phase, ready=u.ready,
                          delivery=u.delivery, market=u.market, furnishing=u.furnishing, land_use=u.land_use,
                          utilities=u.utilities)
             for u in cat.units}
    shelf = Shelf(items=items, listed={u.code: float(u.listed_day) for u in cat.units},
                  gone={u.code: float(g) for u, g in zip(cat.units, cat.gone, strict=True)})
    out: dict[int, History] = defaultdict(History)
    e = world.events
    code = [u.code for u in cat.units]
    filters = iter(sorted(world.filters, key=lambda f: (f.customer, f.t)))
    by_customer: dict[int, list[Mapping[str, object]]] = defaultdict(list)
    for f in filters:
        by_customer[f.customer].append(f.filters)
    used: dict[int, int] = defaultdict(int)
    for i in range(len(e)):
        c, kind, t = e.customer[i], KINDS[e.kind[i]], e.t[i]
        u = code[e.unit[i]] if e.unit[i] >= 0 else None
        if kind is InteractionKind.IMPRESSION:
            out[c].seen.append((t, u or ""))
        elif kind is InteractionKind.FILTER:
            out[c].acts.append(Act(t, kind, filters=by_customer[c][used[c]]))
            used[c] += 1
        elif kind is InteractionKind.SEARCH:
            out[c].acts.append(Act(t, kind, market=MARKETS[e.market[i]]))
        else:
            out[c].acts.append(Act(t, kind, u, None if math.isnan(e.value[i]) else float(e.value[i])))
    for p in world.prefs:
        out[p.customer].stated.append((p.t, p.field, p.value))
    for x in world.chat:
        out[x.customer].chat.append((x.t, code[x.unit], x.feedback, x.reason))
    for v in world.favorites:
        out[v.customer].favorites.append((v.t, code[v.unit]))
    for v in world.bookings:
        out[v.customer].bookings.append((v.t, code[v.unit]))
    for h in out.values():
        h.acts.sort(key=lambda a: a.t)
    return shelf, dict(out)


# ---------------------------------------------------------------------------------------------------- one moment
@dataclass(slots=True)
class State:
    """One customer at time t, as phase 1 and the features need them."""
    profile: Profile
    shares: dict[Market, float]                  # the market mix (empty: nothing known)
    searched: set[Market]                        # markets Daleel searched for them in the last 7 days
    opened: dict[str, int]                       # code → times opened
    last_opened: dict[str, float]
    dwell: dict[str, float]                      # code → longest stay (s)
    saved: set[str]
    shown: set[str]
    liked_chat: set[str]
    seen: dict[str, int]                         # code → times shown as a card
    skipped: dict[str, int]                      # code → shown in the last 14 days and not opened after
    recent: list[str]                            # opened in the last 30 days
    active_days: int
    first: float
    last: float


def state_at(h: History, t: float, markets: Mapping[str, Market], cfg: RecoSettings) -> State:
    """The customer at time t: what phase 1 would build from the database at that moment (same weights, same
    half-lives, the same 60-day window, the same market mix), plus the counts the features need."""
    since = t - cfg.history_days
    hl = cfg.half_life_days
    acts = h.acts[:bisect.bisect_left([a.t for a in h.acts], t)]
    weights: dict[str, float] = defaultdict(float)
    touches: list[tuple[str | Market, float, float]] = []      # (code or market, weight, when)
    filters: list[FilterUse] = []
    opened: dict[str, int] = defaultdict(int)
    last_opened: dict[str, float] = {}
    dwell: dict[str, float] = defaultdict(float)
    long_dwell: set[str] = set()
    searched: set[Market] = set()
    days: set[int] = set()
    for a in acts:
        if a.t < since:
            continue
        if a.t >= t - 7:
            days.add(math.floor(a.t))
        fade = decay(t - a.t, hl)
        if a.kind is InteractionKind.FILTER and a.filters is not None:
            filters.append(_filter_use(a.filters, FILTER_WEIGHT * fade))
            continue
        if a.kind is InteractionKind.SEARCH and a.market is not None:
            touches.append((a.market, SEARCH_WEIGHT, a.t))
            if a.t >= t - 7:
                searched.add(a.market)
            continue
        if a.code is None:
            continue
        if a.kind is InteractionKind.DWELL:
            seconds = a.value or 0.0
            w = DWELL_WEIGHT if seconds >= LONG_DWELL_S else SHORT_DWELL_WEIGHT
            weights[a.code] += w * fade
            touches.append((a.code, w, a.t))
            dwell[a.code] = max(dwell[a.code], seconds)
            if seconds >= LONG_DWELL_S:
                long_dwell.add(a.code)
        elif a.kind in KIND_WEIGHT and a.kind is not InteractionKind.FAVORITE:
            weights[a.code] += KIND_WEIGHT[a.kind] * fade
            touches.append((a.code, KIND_WEIGHT[a.kind], a.t))
        if a.kind is InteractionKind.CLICK:
            opened[a.code] += 1
            last_opened[a.code] = a.t
    liked: dict[str, str] = {}
    saved: set[str] = set()
    for ft, c in h.favorites:
        if ft < t:
            weights[c] += KIND_WEIGHT[InteractionKind.FAVORITE] * decay(t - ft, hl)
            touches.append((c, KIND_WEIGHT[InteractionKind.FAVORITE], ft))
            liked.setdefault(c, "حفظتها")
            saved.add(c)
    rejected: dict[str, FeedbackReason] = {}
    shown: set[str] = set()
    liked_chat: set[str] = set()
    for ct, c, fb, reason in h.chat:
        if ct >= t:
            continue
        shown.add(c)
        if fb is UnitFeedback.LIKED:
            weights[c] += LIKED_WEIGHT * decay(t - ct, hl)
            touches.append((c, LIKED_WEIGHT, ct))
            liked.setdefault(c, "عجبتك")
            liked_chat.add(c)
        elif fb is UnitFeedback.REJECTED:
            rejected[c] = reason
        elif ct >= since:
            touches.append((c, SHOWN_WEIGHT, ct))
    for bt, c in h.bookings:
        if bt < t:
            weights[c] += BOOKED_WEIGHT * decay(t - bt, hl)
            touches.append((c, BOOKED_WEIGHT, bt))
            liked.setdefault(c, "حجزتها")
    for c in rejected:
        weights.pop(c, None)
        liked.pop(c, None)
    stated: dict[PreferenceField, str] = {}
    for st, f, v in h.stated:
        if st < t:
            stated[f] = v
    positives = (set(liked) | long_dwell | {c for c, n in opened.items() if n >= 2}) - set(rejected)
    profile = Profile(stated=stated, signals=tuple(Signal(c, round(w, 4)) for c, w in weights.items() if w > 0),
                      filters=tuple(filters), liked=tuple(Liked(c, how) for c, how in liked.items()),
                      rejected=rejected, positives=frozenset(positives))
    seen: dict[str, int] = defaultdict(int)
    shown_at: dict[str, float] = {}
    for st, c in h.seen[:bisect.bisect_left([s for s, _ in h.seen], t)]:
        seen[c] += 1
        if st >= t - 14:
            shown_at[c] = st
    skipped = {c: 1 for c, st in shown_at.items() if last_opened.get(c, -1.0) < st}
    at = START + timedelta(days=t)                     # the mix only uses ages: any origin will do
    interest = mix((Touch(x if isinstance(x, Market) else markets[x], w, START + timedelta(days=wt))
                    for x, w, wt in touches if isinstance(x, Market) or (x in markets and x not in rejected)),
                   at, cfg.market_half_life_days)
    return State(profile=profile, shares=dict(interest.shares), searched=searched, opened=dict(opened),
                 last_opened=last_opened, dwell=dict(dwell), saved=saved, shown=shown, liked_chat=liked_chat,
                 seen=dict(seen), skipped=skipped, recent=[c for c, lt in last_opened.items() if lt >= t - 30],
                 active_days=len(days), first=h.first(), last=acts[-1].t if acts else -math.inf)


def _filter_use(context: Mapping[str, object], weight: float) -> FilterUse:
    """The units page's filters as phase 1 reads them (a type may come as one value or a list)."""
    types = context.get("type")
    price_max = context.get("price_max")
    garden, ready = context.get("garden"), context.get("ready")
    return FilterUse(weight=weight,
                     unit_types=tuple(str(x) for x in types) if isinstance(types, list | tuple)
                     else (str(types),) if isinstance(types, str) else (),
                     price_max=int(price_max) if isinstance(price_max, int | float) else None,
                     garden=garden if isinstance(garden, bool) else None,
                     ready=ready if isinstance(ready, bool) else None)


# ---------------------------------------------------------------------------------------------------- everyone
@dataclass(frozen=True, slots=True)
class Crowd:
    """What all customers did up to t: phase 1's shared numbers and the raw opens of the last 7 days."""
    shared: Shared
    opens_7d: Mapping[str, int]


def crowd_at(histories: Iterable[History], t: float, cfg: RecoSettings) -> Crowd:
    """Popularity (the last `popular_days`) and co-occurrence (the last `history_days`) as phase 1 computes them
    from the database at that moment."""
    hot_since, since = t - cfg.popular_days, t - cfg.history_days
    heat: dict[str, float] = defaultdict(float)
    opens: dict[str, int] = defaultdict(int)
    baskets: list[frozenset[str]] = []
    for h in histories:
        basket: set[str] = set()
        clicks: dict[str, int] = defaultdict(int)
        for a in h.acts[bisect.bisect_left([x.t for x in h.acts], since):bisect.bisect_left([x.t for x in h.acts], t)]:
            if a.code is None:
                continue
            if a.t >= hot_since:
                if a.kind is InteractionKind.DWELL:
                    heat[a.code] += 1.0 if (a.value or 0) >= LONG_DWELL_S else 0.0
                else:
                    heat[a.code] += POPULAR_WEIGHT.get(a.kind, 0.0)
                if a.kind is InteractionKind.CLICK:
                    opens[a.code] += 1
            if a.kind is InteractionKind.CLICK:
                clicks[a.code] += 1
            elif a.kind is InteractionKind.DWELL and (a.value or 0) >= LONG_DWELL_S:
                basket.add(a.code)
        basket |= {c for c, n in clicks.items() if n >= 2}
        basket |= {c for ft, c in h.favorites if ft < t}
        for bt, c in h.bookings:
            if hot_since <= bt < t:
                heat[c] += POPULAR_BOOKING
        if len(basket) >= 2:
            baskets.append(frozenset(basket))
    return Crowd(shared=Shared(popular=popularity(heat), cooccur=cooccurrence(baskets)), opens_7d=dict(opens))


def labels_at(h: History, t: float, horizon: float = HORIZON) -> dict[str, int]:
    """What the customer did with each unit in (t, t + horizon], graded 1 (opened) .. 4 (a viewing booked)."""
    out: dict[str, int] = defaultdict(int)

    def grade(code: str, g: int) -> None:
        out[code] = max(out[code], g)

    end = t + horizon
    for a in h.acts[bisect.bisect_right([x.t for x in h.acts], t):]:
        if a.t > end:
            break
        if a.code is None:
            continue
        if a.kind is InteractionKind.CLICK:
            grade(a.code, 1)
        elif a.kind is InteractionKind.ASK_DALEEL or (a.kind is InteractionKind.DWELL
                                                       and (a.value or 0) >= LONG_DWELL_S):
            grade(a.code, 2)
    for ft, c in h.favorites:
        if t < ft <= end:
            grade(c, 3)
    for ct, c, fb, _ in h.chat:
        if t < ct <= end and fb is UnitFeedback.LIKED:
            grade(c, 3)
    for bt, c in h.bookings:
        if t < bt <= end:
            grade(c, 4)
    return dict(out)


# ---------------------------------------------------------------------------------------------------- the numbers
class Featurizer:
    """A snapshot's candidates → their feature rows (FEATURES order)."""

    def __init__(self, shelf: Shelf, cfg: RecoSettings) -> None:
        self.shelf = shelf
        self.cfg = cfg
        self.markets = {c: it.market for c, it in shelf.items.items()}
        self.of_market = {m: frozenset(c for c, x in self.markets.items() if x is m) for m in MARKETS}

    def rows(self, s: State, crowd: Crowd, codes: Sequence[str], t: float) -> np.ndarray:
        items, cfg = self.shelf.items, self.cfg
        X = np.full((len(codes), len(FEATURES)), np.nan, dtype=np.float32)
        profiles = {m: s.profile.within(self.of_market[m], m) for m in MARKETS}
        shared = {m: Shared(popular=popularity({c: v for c, v in crowd.shared.popular.items()
                                                if c in self.of_market[m]}), cooccur=crowd.shared.cooccur)
                  for m in MARKETS}
        top = max(s.shares, key=lambda m: s.shares[m]) if s.shares else None
        budget_raw = s.profile.stated.get(PreferenceField.BUDGET_TOTAL)
        budget = int(budget_raw) if budget_raw and budget_raw.isdigit() else None
        anchors = {m: self._anchor(s, m) for m in MARKETS}
        recent = {m: [items[c] for c in s.recent[-10:] if self.markets.get(c) is m] for m in MARKETS}
        for i, code in enumerate(codes):
            it, m = items[code], self.markets[code]
            x = X[i]
            sc = score(it, profiles[m], shared[m], items, cfg)
            for part in ("stated", "implicit", "similar", "cooccur", "popular"):
                if part in sc.parts:
                    x[F[f"rule_{part}"]] = sc.parts[part]
            x[F["rule_score"]] = sc.score
            x[F["is_rent"]], x[F["is_land"]] = m is Market.RENT, m is Market.LAND
            x[F["mkt_share"]] = s.shares.get(m, 0.0)
            x[F["mkt_top"]] = top is m
            x[F["mkt_searched_7d"]] = m in s.searched
            if budget and m is not Market.RENT and it.price:
                x[F["price_vs_budget"]] = it.price / budget
            price_at, area_at = anchors[m]
            if price_at and it.price:
                x[F["price_vs_opened"]] = it.price / price_at
            if area_at:
                x[F["area_vs_opened"]] = it.area / area_at
            if recent[m]:
                x[F["sim_opened_max"]] = max(similarity(it, r) for r in recent[m] if r.code != code) \
                    if any(r.code != code for r in recent[m]) else np.nan
            x[F["opened_n"]] = s.opened.get(code, 0)
            if code in s.last_opened:
                x[F["days_since_opened"]] = t - s.last_opened[code]
            x[F["dwell_max_s"]] = s.dwell.get(code, 0.0)
            x[F["saved"]] = code in s.saved
            x[F["shown_chat"]] = code in s.shown
            x[F["liked_chat"]] = code in s.liked_chat
            x[F["seen_n"]] = s.seen.get(code, 0)
            x[F["skipped_14d"]] = s.skipped.get(code, 0)
            x[F["days_listed"]] = t - self.shelf.listed[code]
            x[F["pop_7d"]] = math.log1p(crowd.opens_7d.get(code, 0))
            x[F["ready"]], x[F["garden"]] = it.ready, it.garden
            x[F["active_days_7d"]] = s.active_days
            x[F["opened_total"]] = math.log1p(sum(s.opened.values()))
            x[F["days_since_first"]] = t - s.first if math.isfinite(s.first) else np.nan
            x[F["days_since_last"]] = t - s.last if math.isfinite(s.last) else np.nan
        return X

    def _anchor(self, s: State, m: Market) -> tuple[float | None, float | None]:
        """The price and area of the units of market m they opened (weighted by how often): what "their range" is
        when they never said a budget (a rent is never saved as one)."""
        got = [(self.shelf.items[c], n) for c, n in s.opened.items() if self.markets.get(c) is m]
        if not got:
            return None, None
        total = sum(n for _, n in got)
        priced = [(it.price, n) for it, n in got if it.price]
        price = sum(p * n for p, n in priced) / sum(n for _, n in priced) if priced else None
        return price, sum(it.area * n for it, n in got) / total


# ---------------------------------------------------------------------------------------------------- the dataset
@dataclass(slots=True)
class Split:
    """One split's rows: X (FEATURES), y (0..4), the group sizes in row order, and for each row its customer,
    snapshot time and unit; `truth` = the hidden utility (simulated data only: the ceiling; nan otherwise)."""
    X: np.ndarray
    y: np.ndarray
    group: np.ndarray
    customer: np.ndarray
    t: np.ndarray
    codes: list[str]
    truth: np.ndarray

    @property
    def groups(self) -> int:
        return len(self.group)

    def bounds(self) -> list[tuple[int, int]]:
        """Each group's [start, end) rows."""
        ends = np.cumsum(self.group)
        return [(int(e - n), int(e)) for e, n in zip(ends, self.group, strict=True)]


@dataclass(frozen=True, slots=True)
class Splits:
    train: Split
    tune: Split
    test: Split
    times: dict[str, list[float]]                 # the snapshot times of each split


def snapshot_times(days: int, tune_from: int, test_from: int) -> dict[str, list[float]]:
    """Every STEP days from day 14 to the last day with a full label window; a split's labels never reach into
    the next split's first snapshot."""
    ts = [float(t) for t in range(14, int(days - HORIZON) + 1, STEP)]
    return {"train": [t for t in ts if t + HORIZON <= tune_from], "tune": [t for t in ts if tune_from <= t
                                                                         and t + HORIZON <= test_from],
            "test": [t for t in ts if t >= test_from]}


def build(world: SimWorld, cfg: RecoSettings | None = None, *, tune_from: int = 119, test_from: int = 147,
          test_groups: int = 1_200, seed: int = 0) -> Splits:
    """The simulator's site → train / tune / test groups (see the module's docstring). The test split ranks the
    whole shelf for each group, so it keeps `test_groups` of its snapshots at random (enough to measure, and the
    build stays a couple of minutes)."""
    cfg = cfg or RecoSettings()
    shelf, histories = from_sim(world)
    feat = Featurizer(shelf, cfg)
    rng = np.random.default_rng(seed)
    index = world.catalog.index
    times = snapshot_times(world.days, tune_from, test_from)
    jobs: dict[str, list[tuple[float, int, dict[str, int]]]] = {k: [] for k in times}
    for name, ts in times.items():
        for t in ts:
            now = set(shelf.available(t))
            for c, h in histories.items():
                if not any(t - ACTIVE <= a.t < t for a in h.acts):
                    continue
                labels = {k: v for k, v in labels_at(h, t).items() if k in now and v > 0}
                if labels:
                    jobs[name].append((t, c, labels))
    if len(jobs["test"]) > test_groups:
        keep = sorted(rng.choice(len(jobs["test"]), size=test_groups, replace=False))
        jobs["test"] = [jobs["test"][i] for i in keep]
    parts = {k: _Rows() for k in times}
    crowds: dict[float, Crowd] = {}
    for name, todo in jobs.items():
        for t, c, labels in todo:
            if t not in crowds:
                crowds[t] = crowd_at(histories.values(), t, cfg)
            h = histories[c]
            shelf_now = shelf.available(t)
            now = set(shelf_now)
            s = state_at(h, t, feat.markets, cfg)
            pool = [k for k in shelf_now if k not in s.profile.rejected]
            if name == "test":
                codes = pool
            else:
                later = sorted({k for st, k in h.seen if t < st <= t + HORIZON and k in now and k not in labels})
                hard = [str(k) for k in rng.choice(later, size=min(HARD_NEGATIVES, len(later)), replace=False)] \
                    if later else []
                easy = [k for k in pool if k not in labels and k not in hard]
                easy = [str(k) for k in rng.choice(easy, size=min(RANDOM_NEGATIVES, len(easy)), replace=False)] \
                    if easy else []
                codes = sorted(set(labels) | set(hard) | set(easy))
            X = feat.rows(s, crowds[t], codes, t)
            truth = world.utility(c, np.array([index[k] for k in codes]), t)
            p = parts[name]
            p.X.append(X)
            p.y.append(np.array([labels.get(k, 0) for k in codes], dtype=np.int8))
            p.group.append(len(codes))
            p.customer.append(np.full(len(codes), c, dtype=np.int32))
            p.t.append(np.full(len(codes), t, dtype=np.float32))
            p.codes.extend(codes)
            p.truth.append(truth.astype(np.float32))
    out = {}
    for name, p in parts.items():
        if not p.X:
            raise ValueError(f"no {name} groups: the simulation is too short or too small")
        out[name] = Split(X=np.vstack(p.X), y=np.concatenate(p.y), group=np.array(p.group, dtype=np.int32),
                          customer=np.concatenate(p.customer), t=np.concatenate(p.t), codes=p.codes,
                          truth=np.concatenate(p.truth))
    return Splits(train=out["train"], tune=out["tune"], test=out["test"], times=times)


@dataclass(slots=True)
class _Rows:
    X: list[np.ndarray] = field(default_factory=list)
    y: list[np.ndarray] = field(default_factory=list)
    group: list[int] = field(default_factory=list)
    customer: list[np.ndarray] = field(default_factory=list)
    t: list[np.ndarray] = field(default_factory=list)
    codes: list[str] = field(default_factory=list)
    truth: list[np.ndarray] = field(default_factory=list)
