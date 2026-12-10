"""The recommender's arithmetic (phase 1): pure functions, no database — so every number can be tested and explained.

A unit's score for one customer (0..100) mixes five components, each 0..1:

    stated     how well it fits what the customer TOLD Daleel (budget, type, garden, ready, view, floor, area ...)
    implicit   how well it fits what their BEHAVIOUR says (units opened / saved / dwelt on, filters they keep using)
    similar    how close it is to a unit they liked, saved or booked
    cooccur    "customers who saved / opened that unit also wanted this one" (only with enough shared customers)
    popular    how wanted it was in the last days, by everyone

    score = Σ weight × component / Σ weight          (over the components that have data for this customer)

Then the house rules: a rejected unit never comes back, a reason they rejected for (price, area, view ...) lowers the
units that share it, and a row never shows a run of near-identical units. Every recommendation carries its reasons:
the two components that pushed it most, said in Arabic ("في حدود ميزانيتك", "شبه A-019 اللي حفظتها").

Every market is scored on its own (batch R3): a flat for rent is compared with flats for rent (its price is a month's
rent, so the purchase budget says nothing about it), a plot with plots (its use, utilities and price per m²). A
customer's Profile is cut to one market with `Profile.within` before scoring that market's units.
"""
from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from daleel.core.config import RecoSettings
from daleel.domain.catalog import FLOOR_BANDS, UnitDetails
from daleel.domain.crm import FloorPref
from daleel.domain.enums import ConstructionStatus, FeedbackReason, Market, PreferenceField


# ---------------------------------------------------------------------------------------------------- the units
@dataclass(frozen=True, slots=True)
class Item:
    """What the recommender knows about one AVAILABLE unit."""
    code: str
    unit_type: str               # "apartment_3br"
    type_ar: str                 # "شقة 3 غرف"
    bedrooms: int
    price: int | None            # None: the price may not be said now
    area: float
    garden: bool
    floor: int
    view: str
    finishing: str
    phase: str
    ready: bool                  # its phase is built (delivered now)
    delivery: date               # a rental's or a plot's: "متاحة من"
    market: Market = Market.SALE
    furnishing: str | None = None    # a flat for rent's (batch R3)
    land_use: str | None = None      # a plot's
    utilities: str | None = None     # a plot's

    @classmethod
    def of(cls, u: UnitDetails, market: Market = Market.SALE, *, furnishing: str | None = None,
           land_use: str | None = None, utilities: str | None = None) -> Item:
        return cls(code=u.unit_code, unit_type=u.unit_type.value, type_ar=u.unit_type_ar, bedrooms=u.bedrooms,
                   price=u.price_egp, area=float(u.area_m2), garden=u.garden_m2 > 0, floor=u.floor,
                   view=u.view.value, finishing=u.finishing.value, phase=u.phase_code,
                   ready=u.construction_status is ConstructionStatus.READY, delivery=u.delivery_date,
                   market=market, furnishing=furnishing, land_use=land_use, utilities=utilities)

    @property
    def price_per_m2(self) -> float | None:
        return self.price / self.area if self.price is not None and self.area > 0 else None


def floor_band(floor: int) -> FloorPref:
    for band, (low, high) in FLOOR_BANDS.items():
        if floor >= low and (high is None or floor <= high):
            return band
    return FloorPref.HIGH


# ---------------------------------------------------------------------------------------------------- the customer
@dataclass(frozen=True, slots=True)
class Signal:
    """One thing the customer did with a unit, already weighted (kind weight × how recent)."""
    code: str
    weight: float


@dataclass(frozen=True, slots=True)
class Liked:
    """A unit the customer clearly wants, and how ("حفظتها" / "عجبتك" / "حجزتها") — for the "شبه ..." reason."""
    code: str
    how_ar: str


@dataclass(frozen=True, slots=True)
class FilterUse:
    """Filters the customer applied on the units page (the filters they keep coming back to), weighted."""
    weight: float
    unit_types: tuple[str, ...] = ()
    price_max: int | None = None
    garden: bool | None = None
    ready: bool | None = None


@dataclass(frozen=True, slots=True)
class Profile:
    """Everything about ONE customer the score needs (built by services/recommendations.py)."""
    stated: Mapping[PreferenceField, str] = field(default_factory=dict)   # stated / inferred CRM values
    signals: tuple[Signal, ...] = ()                                       # behaviour, weighted
    filters: tuple[FilterUse, ...] = ()
    liked: tuple[Liked, ...] = ()
    rejected: Mapping[str, FeedbackReason] = field(default_factory=dict)   # code → why
    positives: frozenset[str] = frozenset()                                # what co-occurrence starts from

    def within(self, codes: frozenset[str] | set[str], market: Market) -> Profile:
        """The same customer, seen from one market: only what they did with that market's units counts (a flat
        they saved says nothing about the plots they'd like). The units page's filters are the sale page's."""
        return Profile(stated=self.stated, signals=tuple(s for s in self.signals if s.code in codes),
                       filters=self.filters if market is Market.SALE else (),
                       liked=tuple(like for like in self.liked if like.code in codes), rejected=self.rejected,
                       positives=frozenset(c for c in self.positives if c in codes))


EMPTY = Profile()


@dataclass(frozen=True, slots=True)
class Shared:
    """Numbers computed over ALL customers (cached): popularity 0..1 and item-item co-occurrence (cosine)."""
    popular: Mapping[str, float] = field(default_factory=dict)
    cooccur: Mapping[str, Mapping[str, float]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Scored:
    """Output: one unit's score for one customer, with the reasons people read."""
    code: str
    score: int                                  # 0..100
    reasons: tuple[str, ...]                    # the strongest first ("في حدود ميزانيتك (9 مليون)", ...)
    parts: Mapping[str, float]                  # component → 0..1 (for tests, test.py and phase 2's comparisons)


# ---------------------------------------------------------------------------------------------------- components
_STATED_WEIGHT = {PreferenceField.BUDGET_TOTAL: 3.0, PreferenceField.UNIT_TYPE: 3.0,
                  PreferenceField.GARDEN_REQUIRED: 2.0, PreferenceField.READY_NOW: 2.0}

# what the customer told Daleel that can be held against a unit of each market (None: all of it). The budget is a
# purchase budget (a month's rent is never saved as one); a phase, a delivery date or "ready now" belong to flats
# to buy; a plot is only measured by the purchase budget.
_STATED_FOR: dict[Market, frozenset[PreferenceField] | None] = {
    Market.SALE: None,
    Market.RENT: frozenset({PreferenceField.UNIT_TYPE, PreferenceField.GARDEN_REQUIRED, PreferenceField.VIEW,
                            PreferenceField.FLOOR_PREF, PreferenceField.AREA_MIN}),
    Market.LAND: frozenset({PreferenceField.BUDGET_TOTAL}),
}


def stated_fit(item: Item, prefs: Mapping[PreferenceField, str],
               slack: float) -> tuple[float, PreferenceField | None] | None:
    """Input: the unit and the customer's stated values. Output: 0..1 and the best-matched field (for the reason),
    or None when nothing usable was stated."""
    total = got = 0.0
    best: tuple[float, PreferenceField] | None = None
    allowed = _STATED_FOR.get(item.market)
    for f, value in prefs.items():
        if allowed is not None and f not in allowed:
            continue
        m = _match(item, f, value, slack)
        if m is None:
            continue
        w = _STATED_WEIGHT.get(f, 1.0)
        total += w
        got += w * m
        if m >= 0.99 and (best is None or w > best[0]):
            best = (w, f)
    if total == 0:
        return None
    return got / total, best[1] if best else None


def _match(item: Item, f: PreferenceField, v: str, slack: float) -> float | None:
    try:
        match f:
            case PreferenceField.BUDGET_TOTAL:
                if item.price is None:
                    return 0.5
                budget = int(v)
                if item.price <= budget:
                    return 1.0
                over = item.price / budget - 1
                return 0.6 if over <= slack else 0.3 if over <= 2 * slack else 0.0
            case PreferenceField.UNIT_TYPE:
                return 1.0 if item.unit_type == v else 0.0
            case PreferenceField.GARDEN_REQUIRED:
                want = v == "true"
                return 1.0 if item.garden == want else (0.0 if want else 0.6)
            case PreferenceField.READY_NOW:
                return 1.0 if v != "true" or item.ready else 0.2
            case PreferenceField.DELIVERY_BY:
                return 1.0 if item.delivery <= date.fromisoformat(v) else 0.3
            case PreferenceField.PHASE:
                return 1.0 if item.phase == v else 0.3
            case PreferenceField.VIEW:
                return 1.0 if item.view == v else 0.4
            case PreferenceField.FLOOR_PREF:
                return 1.0 if floor_band(item.floor) == FloorPref(v) else 0.3
            case PreferenceField.AREA_MIN:
                need = float(v)
                return 1.0 if item.area >= need else 0.6 if item.area >= 0.9 * need else 0.2
            case _:
                return None             # down payment, installment, purpose, timeline, project: not a unit's trait
    except (ValueError, TypeError):
        return None


def implicit_fit(item: Item, profile: Profile, items: Mapping[str, Item]) -> float | None:
    """How well the unit fits the taste the customer's behaviour shows (units they acted on + filters they use)."""
    samples = [(items[s.code], s.weight) for s in profile.signals if s.code in items]
    total = sum(w for _, w in samples) + sum(f.weight for f in profile.filters)
    if total < 0.5:                                          # a stray click is not a taste
        return None
    types: dict[str, float] = defaultdict(float)
    for it, w in samples:
        types[it.unit_type] += w
    for f in profile.filters:
        for t in f.unit_types:
            types[t] += f.weight / max(len(f.unit_types), 1)
    type_fit = types.get(item.unit_type, 0.0) / max(types.values()) if types else 0.5

    priced = [(it.price, w) for it, w in samples if it.price is not None]
    caps = [(f.price_max, f.weight) for f in profile.filters if f.price_max]
    price_fit = 0.5
    if item.price is not None and (priced or caps):
        scores = []
        if priced:
            center = sum(p * w for p, w in priced) / sum(w for _, w in priced)
            scores.append(math.exp(-abs(item.price - center) / (0.25 * center)))
        if caps:
            cap = sum(c * w for c, w in caps) / sum(w for _, w in caps)
            scores.append(1.0 if item.price <= cap else max(0.0, 1 - (item.price / cap - 1) * 4))
        price_fit = sum(scores) / len(scores)

    areas = [(it.area, w) for it, w in samples]
    area_fit = 0.5
    if areas:
        center_a = sum(a * w for a, w in areas) / sum(w for _, w in areas)
        area_fit = math.exp(-abs(item.area - center_a) / (0.25 * center_a))

    garden_votes = [(1.0 if it.garden else 0.0, w) for it, w in samples] + \
                   [(1.0 if f.garden else 0.0, f.weight) for f in profile.filters if f.garden is not None]
    garden_share = sum(g * w for g, w in garden_votes) / sum(w for _, w in garden_votes) if garden_votes else 0.5
    ready_votes = [(1.0 if it.ready else 0.0, w) for it, w in samples] + \
                  [(1.0 if f.ready else 0.0, f.weight) for f in profile.filters if f.ready is not None]
    ready_share = sum(r * w for r, w in ready_votes) / sum(w for _, w in ready_votes) if ready_votes else 0.5

    return (0.40 * type_fit + 0.25 * price_fit + 0.15 * area_fit
            + 0.10 * (garden_share if item.garden else 1 - garden_share)
            + 0.10 * (ready_share if item.ready else 1 - ready_share))


def _close(x: float | None, y: float | None, near: float, far: float) -> float:
    """1 within `near` (a share of y), 0 from `far` on, a straight line between; 0.5 when either is unknown."""
    if x is None or y is None or y == 0:
        return 0.5
    gap = abs(x - y) / y
    return 1.0 if gap <= near else 0.0 if gap >= far else 1 - (gap - near) / (far - near)


def similarity(a: Item, b: Item) -> float:
    """Two units' closeness 0..1, by what matters in their market (units of two markets are never alike):
        for sale   the same type, a close price and area, the same phase, view and floor band
        for rent   the same type, a close monthly rent and area, the same furnishing and phase
        land       the same use, a close price per m² and area, the same utilities and phase"""
    if a.market is not b.market:
        return 0.0
    if a.market is Market.RENT:
        return (0.35 * (a.unit_type == b.unit_type) + 0.25 * _close(a.price, b.price, 0.15, 0.40)
                + 0.15 * _close(a.area, b.area, 0.15, 0.40) + 0.15 * (a.furnishing == b.furnishing)
                + 0.10 * (a.phase == b.phase))
    if a.market is Market.LAND:
        return (0.30 * (a.land_use == b.land_use) + 0.25 * _close(a.price_per_m2, b.price_per_m2, 0.10, 0.35)
                + 0.20 * _close(a.area, b.area, 0.20, 0.60) + 0.15 * (a.utilities == b.utilities)
                + 0.10 * (a.phase == b.phase))
    return (0.35 * (a.unit_type == b.unit_type) + 0.25 * _close(a.price, b.price, 0.15, 0.40)
            + 0.15 * _close(a.area, b.area, 0.15, 0.40) + 0.10 * (a.phase == b.phase)
            + 0.10 * (a.view == b.view) + 0.05 * (floor_band(a.floor) == floor_band(b.floor)))


def most_similar_liked(item: Item, liked: Sequence[Liked], items: Mapping[str, Item]) -> tuple[float, Liked] | None:
    best: tuple[float, Liked] | None = None
    for like in liked:
        other = items.get(like.code)
        if other is None or other.code == item.code:
            continue
        s = similarity(item, other)
        if best is None or s > best[0]:
            best = (s, like)
    return best


def cooccur_fit(item: Item, profile: Profile, shared: Shared) -> float | None:
    if not profile.positives or not shared.cooccur:
        return None
    row = shared.cooccur.get(item.code, {})
    return max((row.get(p, 0.0) for p in profile.positives if p != item.code), default=0.0)


def cooccurrence(baskets: Iterable[frozenset[str]], min_shared: int = 2) -> dict[str, dict[str, float]]:
    """Input: each customer's set of wanted units. Output: unit → unit → cosine (shared customers / √(n_a·n_b)),
    keeping only pairs wanted together by at least `min_shared` customers (fewer is chance, not taste)."""
    count: dict[str, int] = defaultdict(int)
    pair: dict[tuple[str, str], int] = defaultdict(int)
    for basket in baskets:
        units = sorted(basket)
        for u in units:
            count[u] += 1
        for i, a in enumerate(units):
            for b in units[i + 1:]:
                pair[(a, b)] += 1
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for (a, b), n in pair.items():
        if n >= min_shared:
            cos = n / math.sqrt(count[a] * count[b])
            out[a][b] = out[b][a] = round(cos, 4)
    return dict(out)


def popularity(weights: Mapping[str, float]) -> dict[str, float]:
    """Input: unit → weighted recent activity. Output: unit → 0..1 (the most wanted = 1)."""
    top = max(weights.values(), default=0.0)
    return {code: w / top for code, w in weights.items()} if top > 0 else {}


def decay(age_days: float, half_life_days: float) -> float:
    return float(0.5 ** (max(age_days, 0.0) / half_life_days))


def age_days(then: datetime, now: datetime) -> float:
    return (now - then).total_seconds() / 86_400


# ---------------------------------------------------------------------------------------------------- the score
def penalty(item: Item, rejected: Mapping[str, FeedbackReason], items: Mapping[str, Item]) -> float:
    """A reason the customer rejected a unit for lowers the units sharing it (×0.7 for price, ×0.8 for the others)."""
    factor = 1.0
    for code, reason in rejected.items():
        r = items.get(code)
        if r is None:
            continue
        if reason is FeedbackReason.PRICE:
            if item.price is not None and r.price is not None and item.price >= 0.98 * r.price:
                factor *= 0.7
        elif _shares(item, r, reason):
            factor *= 0.8
    return factor


def _shares(item: Item, r: Item, reason: FeedbackReason) -> bool:
    """Does `item` have the trait the customer rejected `r` for?"""
    match reason:
        case FeedbackReason.AREA:
            return item.area <= r.area
        case FeedbackReason.VIEW:
            return item.view == r.view
        case FeedbackReason.FLOOR:
            return floor_band(item.floor) == floor_band(r.floor)
        case FeedbackReason.DELIVERY:
            return item.delivery >= r.delivery
        case FeedbackReason.FINISHING:
            return item.finishing == r.finishing
        case _:
            return False


def score(item: Item, profile: Profile, shared: Shared, items: Mapping[str, Item], cfg: RecoSettings) -> Scored:
    """Input: one available unit, the customer, the shared numbers, all units by code, the weights. Output: Scored."""
    parts: dict[str, float] = {}
    reasons: dict[str, str] = {}
    stated = stated_fit(item, profile.stated, cfg.budget_slack)
    if stated is not None:
        parts["stated"] = stated[0]
        reasons["stated"] = _stated_reason(item, stated[1], profile.stated)
    implicit = implicit_fit(item, profile, items)
    if implicit is not None:
        parts["implicit"] = implicit
        reasons["implicit"] = "قريبة من الوحدات اللي بتدوّر عليها"
    similar = most_similar_liked(item, profile.liked, items)
    if similar is not None:
        parts["similar"] = similar[0]
        reasons["similar"] = f"شبه {similar[1].code} اللي {similar[1].how_ar}"
    co = cooccur_fit(item, profile, shared)
    if co is not None:
        parts["cooccur"] = co
        reasons["cooccur"] = "عملاء بيدوّروا زيك حفظوها"
    if shared.popular:
        parts["popular"] = shared.popular.get(item.code, 0.0)
        reasons["popular"] = "من الأكتر مشاهدة الأسبوع ده"

    weights = {"stated": cfg.w_stated, "implicit": cfg.w_implicit, "similar": cfg.w_similar,
               "cooccur": cfg.w_cooccur, "popular": cfg.w_popular}
    total_w = sum(weights[k] for k in parts)
    raw = sum(weights[k] * v for k, v in parts.items()) / total_w if total_w else 0.0
    raw *= penalty(item, profile.rejected, items)
    pushes = sorted(((weights[k] * v, k) for k, v in parts.items() if v >= 0.5), reverse=True)
    said = tuple(dict.fromkeys(reasons[k] for _, k in pushes[:2] if reasons.get(k)))
    if item.market is Market.SALE and item.ready and len(said) < 2 and "جاهزة للاستلام" not in " ".join(said):
        said = (*said, "جاهزة للاستلام")
    return Scored(code=item.code, score=round(100 * raw), reasons=said, parts=parts)


def _stated_reason(item: Item, best: PreferenceField | None, prefs: Mapping[PreferenceField, str]) -> str:
    if best is PreferenceField.BUDGET_TOTAL:
        if prefs.get(PreferenceField.UNIT_TYPE) == item.unit_type:
            return f"{item.type_ar} في حدود ميزانيتك"
        return under_budget(item, int(prefs[best]))
    if best is PreferenceField.UNIT_TYPE:
        garden = prefs.get(PreferenceField.GARDEN_REQUIRED) == "true" and item.garden
        return f"{item.type_ar}{' بجنينة' if garden else ''} زي ما طلبت"
    if best is PreferenceField.GARDEN_REQUIRED and item.garden:
        return "بجنينة زي ما طلبت"
    if best is PreferenceField.READY_NOW:
        return "جاهزة للاستلام زي ما طلبت"
    return "مناسبة للي قلته لدليل"


def under_budget(item: Item, budget: int) -> str:
    """"أقل من ميزانيتك بـ 600 ألف" (the gap, to the nearest 100 thousand); a small gap is "في حدود ميزانيتك"."""
    gap = budget - (item.price or budget)
    if gap < 100_000:
        return f"في حدود ميزانيتك ({_millions(budget)})"
    return f"أقل من ميزانيتك بـ {amount_ar(round(gap, -5))}"


def amount_ar(egp: int) -> str:
    """600000 → "600 ألف"، 2400000 → "2.4 مليون"."""
    return _millions(egp) if egp >= 1_000_000 else f"{egp // 1000} ألف"


def _millions(egp: int) -> str:
    m = egp / 1_000_000
    return f"{m:.1f}".rstrip("0").rstrip(".") + " مليون"


def rank(scored: Sequence[Scored], items: Mapping[str, Item], limit: int, *, spread: float = 6.0) -> list[Scored]:
    """The best `limit`, without a run of near-twins: each unit loses `spread` points for every unit of the same
    type, floor band and phase already picked (a greedy, MMR-like re-rank)."""
    left = sorted(scored, key=lambda s: (-s.score, s.code))
    picked: list[Scored] = []
    seen: dict[tuple[str, FloorPref, str], int] = defaultdict(int)

    def key(s: Scored) -> tuple[str, FloorPref, str]:
        it = items[s.code]
        return it.unit_type, floor_band(it.floor), it.phase

    while left and len(picked) < limit:
        best = max(left, key=lambda s: s.score - spread * seen[key(s)])     # ties: the first in (score, code) order
        left.remove(best)
        picked.append(best)
        seen[key(best)] += 1
    return picked
