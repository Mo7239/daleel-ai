"""A synthetic Daleel site to learn recommendations from (phase 2, file 1).

There is no real traffic yet, so this makes a site that behaves like one. Every customer has things the model never
sees — the "ground truth":

    journey     which markets they are after, and how that moves: renting only · renting then buying · buying then
                land · buying and later land too · two markets from the start
    taste       per market: for sale the types, the budget, a garden, a view, a high floor, ready now; for rent the
                types, the monthly rent, the furnishing; for land the use, full utilities, the size, the budget
    idio        a private like / dislike of each unit nobody can explain (a photo, a feeling) — what no model can learn
    habits      how often they come, how choosy they are, whether they talk to Daleel, when they stop coming

What happens on the site, a day at a time:

    a visit     a slate of ten cards from one market (the one they are after that day): most are a search close to
                what they want (with noise: a site is never perfect), a few the most wanted lately, what they opened
                before, a few at random. A card lower in the slate is less likely to be looked at (position bias);
                a card looked at is an IMPRESSION, then maybe a CLICK (+ VIEW), a DWELL (seconds), a FAVORITE, an
                ASK_DALEEL, a viewing BOOKED — each less likely than the one before, all more likely the more they
                like the unit. A filter on the sale page sometimes.
    the chat    for those who talk to Daleel: a SEARCH of that market, what they state (budget, type, garden, ready
                now, view; with a slip now and then), the units Daleel shows, and what they say about them (liked,
                rejected with a reason)
    the shelf   units sell or get rented — to our customers after a viewing, or to people outside the site — and new
                ones are listed through the months

Exposure bias is real here as on any site: a unit never shown can't be clicked, so "no click" often means "never
seen", not "not liked". The impressions are kept so the training can tell the two apart.

Everything is written in the shapes the database keeps (events, stated preferences, units shown in the chat,
favorites, bookings), so features.py runs on this and on the real tables alike. `SimWorld.utility` gives the hidden
truth — only the ceiling in train.py may use it. The same seed always makes the same site.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import numpy as np

from daleel.domain.enums import (
    FeedbackReason,
    Finishing,
    Furnishing,
    InteractionKind,
    LandUse,
    Market,
    PreferenceField,
    UnitFeedback,
    Utilities,
    ViewType,
)

START = datetime(2026, 1, 3, tzinfo=UTC)          # a Saturday; day 0 of the site
MARKETS: tuple[Market, ...] = (Market.SALE, Market.RENT, Market.LAND)
KINDS: tuple[InteractionKind, ...] = (            # the event kinds the site writes, by their index in the log
    InteractionKind.IMPRESSION, InteractionKind.CLICK, InteractionKind.VIEW, InteractionKind.DWELL,
    InteractionKind.FAVORITE, InteractionKind.ASK_DALEEL, InteractionKind.SEARCH, InteractionKind.FILTER)
K = {kind: i for i, kind in enumerate(KINDS)}

SLATE = 10                       # cards per visit
LOOK_DECAY = 0.18                # the card at position p is looked at with 1 / (1 + LOOK_DECAY·p)
CLICK_AT = 3.0                   # the utility at which a looked-at card is opened half the time (choosiness 1)
OUTSIDE_GONE = {Market.SALE: 0.001, Market.RENT: 0.003, Market.LAND: 0.0007}  # a day: sold / rented elsewhere


# ---------------------------------------------------------------------------------------------------- the catalog
@dataclass(frozen=True, slots=True)
class SimUnit:
    """One unit as the site lists it (the same facts as recommender.Item) — and when it appears."""
    code: str
    market: Market
    unit_type: str
    price: int                    # sale and land: the total; rent: a month
    area: float
    garden: bool
    floor: int
    view: str
    finishing: str
    phase: str
    ready: bool                   # built (sale); free now (rent, land) as of its listing
    delivery: date
    furnishing: str | None        # rent only
    land_use: str | None          # land only
    utilities: str | None         # land only
    listed_day: int               # the day it appears on the site


def make_catalog(rng: np.random.Generator) -> list[SimUnit]:
    """About 540 flats to buy (phases 1-3, buildings A-F), 225 to rent (RH) and 135 plots (RM): two thirds listed
    on day 0, a third released through the months (a new phase, new rentals, new plots) as the first ones go."""
    out: list[SimUnit] = []

    def listed() -> int:
        return 0 if rng.random() < 2 / 3 else int(rng.integers(1, 170))

    sale = (("apartment_2br", 0.35, 4_200_000, 7_200_000, 110, 140), ("apartment_3br", 0.35, 6_000_000, 10_500_000,
            140, 185), ("duplex", 0.15, 9_500_000, 15_000_000, 200, 260), ("townhouse", 0.15, 10_500_000, 18_000_000,
            220, 300))
    views = [v.value for v in (ViewType.GARDEN, ViewType.POOL, ViewType.INTERNAL, ViewType.STREET)]
    n = 0
    for t, share, lo, hi, a_lo, a_hi in sale:
        for _ in range(round(540 * share)):
            n += 1
            phase = ("P1", "P2", "P3")[int(rng.choice(3, p=[0.35, 0.40, 0.25]))]
            floor = 0 if t == "townhouse" else int(rng.integers(0, 9))
            view = views[int(rng.choice(4, p=[0.30, 0.20, 0.30, 0.20]))]
            size = float(rng.uniform(0, 1))
            premium = 1 + 0.06 * (view in ("garden", "pool")) + 0.01 * floor
            price = int(round((lo + (hi - lo) * size) * premium * rng.uniform(0.95, 1.05), -4))
            out.append(SimUnit(code=f"{'ABCDEF'[n % 6]}-{n:03d}", market=Market.SALE, unit_type=t,
                               price=price, area=round(a_lo + (a_hi - a_lo) * size, 1),
                               garden=t == "townhouse" or (floor == 0 and rng.random() < 0.6), floor=floor, view=view,
                               finishing=(Finishing.FULLY_FINISHED if rng.random() < 0.55
                                          else Finishing.SEMI_FINISHED).value,
                               phase=phase, ready=phase == "P1",
                               delivery=date(2026 if phase == "P1" else 2027 if phase == "P2" else 2028, 6, 30),
                               furnishing=None, land_use=None, utilities=None, listed_day=listed()))
    furnishings = [f.value for f in (Furnishing.UNFURNISHED, Furnishing.SEMI_FURNISHED, Furnishing.FURNISHED)]
    for i in range(225):
        t = "apartment_2br" if rng.random() < 0.6 else "apartment_3br"
        size = float(rng.uniform(0, 1))
        furn = furnishings[int(rng.choice(3, p=[0.35, 0.30, 0.35]))]
        base = (6_000 + 5_000 * size) if t == "apartment_2br" else (9_000 + 7_000 * size)
        rent = int(round(base * (1 + 0.15 * furnishings.index(furn)) * rng.uniform(0.95, 1.05), -2))
        day = listed()
        out.append(SimUnit(code=f"RH-{i + 1:03d}", market=Market.RENT, unit_type=t, price=rent,
                           area=round((90 + 40 * size) if t == "apartment_2br" else (130 + 50 * size), 1),
                           garden=False, floor=int(rng.integers(0, 8)), view=views[int(rng.integers(0, 4))],
                           finishing=Finishing.FULLY_FINISHED.value, phase="R1", ready=True,
                           delivery=(START + timedelta(days=day + int(rng.integers(0, 30)))).date(),
                           furnishing=furn, land_use=None, utilities=None, listed_day=day))
    uses = [u.value for u in (LandUse.RESIDENTIAL, LandUse.COMMERCIAL, LandUse.ADMINISTRATIVE, LandUse.MIXED)]
    utils = [u.value for u in (Utilities.FULL, Utilities.PARTIAL, Utilities.NONE)]
    for i in range(135):
        use = uses[int(rng.choice(4, p=[0.55, 0.20, 0.10, 0.15]))]
        util = utils[int(rng.choice(3, p=[0.50, 0.35, 0.15]))]
        area = float(round(rng.uniform(300, 1000), -1))
        per_m2 = rng.uniform(7_000, 12_000) * (1.3 if use == "commercial" else 1.1 if use == "mixed" else 1.0) \
            * (1.15 if util == "full" else 0.9 if util == "none" else 1.0)
        day = listed()
        out.append(SimUnit(code=f"RM-{i + 1:03d}", market=Market.LAND, unit_type="land_plot",
                           price=int(round(area * per_m2, -4)), area=area, garden=False, floor=0,
                           view=ViewType.STREET.value, finishing=Finishing.SEMI_FINISHED.value, phase="L1", ready=True,
                           delivery=(START + timedelta(days=day)).date(), furnishing=None, land_use=use,
                           utilities=util, listed_day=day))
    return out


class Catalog:
    """The units as arrays (one row per unit, in `units` order), and when each one leaves the shelf."""

    def __init__(self, units: list[SimUnit]) -> None:
        self.units = units
        self.index = {u.code: i for i, u in enumerate(units)}
        self.market = np.array([MARKETS.index(u.market) for u in units], dtype=np.int8)
        self.price = np.array([u.price for u in units], dtype=np.float64)
        self.area = np.array([u.area for u in units], dtype=np.float64)
        self.garden = np.array([u.garden for u in units], dtype=bool)
        self.floor = np.array([u.floor for u in units], dtype=np.int16)
        self.ready = np.array([u.ready for u in units], dtype=bool)
        self.listed = np.array([u.listed_day for u in units], dtype=np.float64)
        self.gone = np.full(len(units), np.inf)                     # the day (fractional) it left; inf: never
        self.types = np.array([u.unit_type for u in units], dtype=object)
        self.view = np.array([u.view for u in units], dtype=object)
        self.furnishing = np.array([u.furnishing or "" for u in units], dtype=object)
        self.land_use = np.array([u.land_use or "" for u in units], dtype=object)
        self.utilities = np.array([u.utilities or "" for u in units], dtype=object)
        self.of_market = [np.flatnonzero(self.market == m) for m in range(len(MARKETS))]

    def available(self, m: int, t: float) -> np.ndarray:
        """The units of market m on the shelf at time t (days since START)."""
        idx = self.of_market[m]
        return idx[(self.listed[idx] <= t) & (self.gone[idx] > t)]


# ---------------------------------------------------------------------------------------------------- customers
@dataclass(frozen=True, slots=True)
class SaleTaste:
    types: frozenset[str]
    budget: int
    garden: float                 # how much a garden adds (-0.3 .. 1.2)
    view: str | None              # a view they want (None: any)
    high_floor: bool | None       # True: high, False: low, None: any
    ready_now: bool


@dataclass(frozen=True, slots=True)
class RentTaste:
    types: frozenset[str]
    rent_max: int                 # a month
    furnishing: str | None        # the furnishing they want (None: any)


@dataclass(frozen=True, slots=True)
class LandTaste:
    uses: frozenset[str]
    budget: int
    area: float                   # the size they have in mind
    full_utilities: bool


@dataclass(frozen=True, slots=True)
class Leg:
    """From `day` on, the customer's attention split between markets (weights sum to 1)."""
    day: int
    mix: tuple[float, float, float]           # sale, rent, land


@dataclass(slots=True)
class SimCustomer:
    """A customer and everything about them the model never sees."""
    code: str                                  # "c-00042"
    arrive: int
    leave: int                                 # the day they stop coming (or buy and go)
    visits_a_week: float
    choosy: float                              # 0.5 (decides fast) .. 1.3 (hesitant): the click curve's width
    serious: float                             # 0..1: how ready to act (book, buy) — most just look
    chatty: bool                               # talks to Daleel
    story: str                                 # "rent", "rent→sale", "sale→land", "sale+land later", "sale+rent" …
    legs: list[Leg]
    sale: SaleTaste | None
    rent: RentTaste | None
    land: LandTaste | None
    idio: np.ndarray                           # a private like/dislike of every unit (float32, catalog order)
    settled: set[int] = field(default_factory=set)   # markets they bought / rented in (no more visits there)
    done: bool = False                         # settled in every market they are after: no more visits

    def mix(self, day: float) -> tuple[float, float, float]:
        now = self.legs[0].mix
        for leg in self.legs:
            if leg.day <= day:
                now = leg.mix
        return now


def _price_fit(price: np.ndarray, budget: float) -> np.ndarray:
    """0 within the budget and not far below it; steeply negative above it (down to -6), a little negative far
    below."""
    r = price / budget
    fit = -3.0 * np.maximum(r - 1.0, 0.0) * (1 + 4 * np.maximum(r - 1.1, 0.0)) - 0.8 * np.maximum(0.65 - r, 0.0)
    return np.asarray(np.maximum(fit, -6.0), dtype=np.float64)


# ---------------------------------------------------------------------------------------------------- the records
@dataclass(slots=True)
class EventLog:
    """Events as columns (one row per event, in time order per customer) — `interaction_event`'s shape.

    customer  the customer's index (SimWorld.customers)        unit      the unit's index (-1: none)
    kind      index into KINDS                                  t         days since START (fractional)
    value     DWELL: seconds; otherwise nan                     market    SEARCH: index into MARKETS; else -1
    position  IMPRESSION / CLICK: the card's place in the slate (0 = first); else -1
    """
    customer: list[int] = field(default_factory=list)
    unit: list[int] = field(default_factory=list)
    kind: list[int] = field(default_factory=list)
    t: list[float] = field(default_factory=list)
    value: list[float] = field(default_factory=list)
    market: list[int] = field(default_factory=list)
    position: list[int] = field(default_factory=list)

    def add(self, c: int, kind: InteractionKind, t: float, unit: int = -1, value: float = math.nan,
            market: int = -1, position: int = -1) -> None:
        self.customer.append(c)
        self.unit.append(unit)
        self.kind.append(K[kind])
        self.t.append(t)
        self.value.append(value)
        self.market.append(market)
        self.position.append(position)

    def arrays(self) -> dict[str, np.ndarray]:
        """The columns as numpy arrays (what features.py reads)."""
        return {"customer": np.array(self.customer, dtype=np.int32), "unit": np.array(self.unit, dtype=np.int32),
                "kind": np.array(self.kind, dtype=np.int8), "t": np.array(self.t, dtype=np.float64),
                "value": np.array(self.value, dtype=np.float32), "market": np.array(self.market, dtype=np.int8),
                "position": np.array(self.position, dtype=np.int16)}

    def __len__(self) -> int:
        return len(self.kind)


@dataclass(frozen=True, slots=True)
class StatedPref:
    """What the customer told Daleel (`lead_preference`)."""
    customer: int
    field: PreferenceField
    value: str
    t: float


@dataclass(frozen=True, slots=True)
class ChatUnit:
    """A unit Daleel showed in the chat and what the customer said of it (`lead_unit`)."""
    customer: int
    unit: int
    feedback: UnitFeedback
    reason: FeedbackReason
    t: float


@dataclass(frozen=True, slots=True)
class FilterUse:
    """Filters applied on the sale page (an event's context)."""
    customer: int
    t: float
    filters: dict[str, str | int | bool]


@dataclass(frozen=True, slots=True)
class Visit:
    """A unit-level fact with a time: a favorite, a booked viewing, a purchase."""
    customer: int
    unit: int
    t: float


# ---------------------------------------------------------------------------------------------------- the world
@dataclass
class SimWorld:
    """Everything the run made. The records are what the site keeps; `customers` (journeys, tastes) and
    `utility` are the hidden truth."""
    seed: int
    days: int
    catalog: Catalog
    customers: list[SimCustomer]
    events: EventLog
    prefs: list[StatedPref]
    chat: list[ChatUnit]
    filters: list[FilterUse]
    favorites: list[Visit]
    bookings: list[Visit]
    purchases: list[Visit]

    def at(self, t: float) -> datetime:
        return START + timedelta(days=t)

    def utility(self, c: int, units: np.ndarray, t: float) -> np.ndarray:
        """THE HIDDEN TRUTH (the ceiling only): how much customer c likes each unit at time t, their attention to
        its market included (a unit of a market they are not after now is worth little to them now)."""
        cust = self.customers[c]
        mix = cust.mix(t)
        out = np.empty(len(units))
        for m in range(len(MARKETS)):
            sel = self.catalog.market[units] == m
            if sel.any():
                out[sel] = _utility(cust, m, self.catalog, units[sel]) + 2.0 * math.log(mix[m] + 0.02)
        return out

    def report(self) -> str:
        """The numbers that say whether the site behaves like one."""
        kinds = Counter(KINDS[k] for k in self.events.kind)
        shown, clicks = kinds[InteractionKind.IMPRESSION], kinds[InteractionKind.CLICK]
        stories = Counter(c.story for c in self.customers)
        by_month: dict[int, Counter[int]] = {}
        for k, u, t in zip(self.events.kind, self.events.unit, self.events.t, strict=True):
            if k == K[InteractionKind.CLICK]:
                by_month.setdefault(int(t // 30.5), Counter())[int(self.catalog.market[u])] += 1
        lines = [f"seed {self.seed} · {self.days} days · {len(self.catalog.units)} units · "
                 f"{len(self.customers)} customers",
                 "events: " + " · ".join(f"{k.value} {kinds[k]:,}" for k in KINDS),
                 f"opened {clicks / max(shown, 1):.1%} of the cards looked at · {len(self.favorites):,} favorites · "
                 f"{len(self.bookings):,} viewings booked · {len(self.purchases):,} bought / rented here",
                 f"chat: {len(self.prefs):,} stated preferences · {len(self.chat):,} units shown "
                 f"({sum(c.feedback is UnitFeedback.LIKED for c in self.chat)} liked, "
                 f"{sum(c.feedback is UnitFeedback.REJECTED for c in self.chat)} rejected)",
                 "stories: " + " · ".join(f"{s} {n}" for s, n in stories.most_common()),
                 f"units gone by the end: {int(np.isfinite(self.catalog.gone).sum())} of {len(self.catalog.units)}",
                 "opens by month (sale / rent / land):"]
        for month in sorted(by_month):
            got = by_month[month]
            total = sum(got.values())
            lines.append(f"  month {month + 1}: " + " / ".join(f"{got[m] / total:.0%}" for m in range(3))
                         + f"  ({total:,})")
        return "\n".join(lines)

    def timeline(self, c: int, limit: int = 40) -> list[str]:
        """One customer's story as the site saw it (for test.py): the hidden part first, then the records."""
        cust = self.customers[c]
        head = [f"{cust.code}: {cust.story} · arrives day {cust.arrive} · leaves day {cust.leave} · "
                f"{cust.visits_a_week:.1f} visits a week · choosy {cust.choosy:.2f} · serious {cust.serious:.2f} · "
                f"chat {cust.chatty}",
                *(f"  from day {leg.day}: sale {leg.mix[0]:.0%} rent {leg.mix[1]:.0%} land {leg.mix[2]:.0%}"
                  for leg in cust.legs),
                f"  hidden taste: sale={cust.sale} rent={cust.rent} land={cust.land}"]
        rows: list[tuple[float, str]] = []
        e = self.events
        for i in range(len(e)):
            if e.customer[i] != c or KINDS[e.kind[i]] in (InteractionKind.IMPRESSION, InteractionKind.FILTER):
                continue
            kind = KINDS[e.kind[i]]
            what = (self.catalog.units[e.unit[i]].code if e.unit[i] >= 0
                    else MARKETS[e.market[i]].value if e.market[i] >= 0 else "")
            extra = f" {e.value[i]:.0f}s" if kind is InteractionKind.DWELL else ""
            rows.append((e.t[i], f"{kind.value:<11} {what}{extra}"))
        rows += [(p.t, f"stated      {p.field.value}={p.value}") for p in self.prefs if p.customer == c]
        rows += [(f.t, f"filter      {f.filters}") for f in self.filters if f.customer == c]
        rows += [(x.t, f"chat {x.feedback.value:<6} {self.catalog.units[x.unit].code} {x.reason.value}")
                 for x in self.chat if x.customer == c]
        rows += [(b.t, f"BOOKED      {self.catalog.units[b.unit].code}") for b in self.bookings if b.customer == c]
        rows += [(b.t, f"BOUGHT      {self.catalog.units[b.unit].code}") for b in self.purchases if b.customer == c]
        rows.sort()
        return head + [f"  {self.at(t):%Y-%m-%d %H:%M}  {s}" for t, s in rows[:limit]]


def _utility(cust: SimCustomer, m: int, cat: Catalog, idx: np.ndarray) -> np.ndarray:
    """How much the customer likes these units of market m (their own taste + their private like), before attention
    to the market. From about -9 (nothing they want, far over budget) to 4; a close match is 2 to 3.5."""
    u = cust.idio[idx].astype(np.float64)
    if m == 0 and cust.sale is not None:
        s = cust.sale
        u += np.where(np.isin(cat.types[idx], list(s.types)), 1.2, -0.8) + _price_fit(cat.price[idx], s.budget)
        u += s.garden * cat.garden[idx]
        if s.view:
            u += 0.5 * (cat.view[idx] == s.view)
        if s.high_floor is not None:
            u += 0.4 * ((cat.floor[idx] >= 4) == s.high_floor)
        if s.ready_now:
            u += np.where(cat.ready[idx], 0.7, -0.6)
    elif m == 1 and cust.rent is not None:
        r = cust.rent
        u += np.where(np.isin(cat.types[idx], list(r.types)), 1.0, -0.6) + _price_fit(cat.price[idx], r.rent_max)
        if r.furnishing:
            u += np.where(cat.furnishing[idx] == r.furnishing, 0.8, -0.3)
    elif m == 2 and cust.land is not None:
        g = cust.land
        u += np.where(np.isin(cat.land_use[idx], list(g.uses)), 1.2, -1.0) + _price_fit(cat.price[idx], g.budget)
        u -= 1.5 * np.abs(np.log(cat.area[idx] / g.area))
        if g.full_utilities:
            u += np.where(cat.utilities[idx] == "full", 0.8, np.where(cat.utilities[idx] == "none", -0.8, -0.2))
    else:
        u -= 3.0                                        # a market they have no taste for at all
    return np.asarray(u, dtype=np.float64)


def day_of(t: float) -> int:
    return math.floor(t)


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


# ---------------------------------------------------------------------------------------------------- the run
STORIES = (("sale", 0.33), ("rent", 0.12), ("land", 0.08), ("rent→sale", 0.15), ("sale→land", 0.10),
           ("sale+land later", 0.10), ("sale+rent", 0.07), ("rent+land", 0.05))


class Simulator:
    """`Simulator(seed=7).run()` → a SimWorld. `customers` and `days` set the size (4,000 over 26 weeks: about a
    minute on a laptop)."""

    def __init__(self, seed: int = 7, customers: int = 4_000, days: int = 182) -> None:
        self.seed = seed
        self.n_customers = customers
        self.days = days
        self.rng = np.random.default_rng(seed)

    # ---------------------------------------------------------------- customers
    def _customer(self, i: int, cat: Catalog) -> SimCustomer:
        rng = self.rng
        story = STORIES[int(rng.choice(len(STORIES), p=[p for _, p in STORIES]))][0]
        arrive = int(rng.integers(0, self.days - 10))
        stay = 10 + int(rng.exponential(50))
        switch = arrive + int(rng.uniform(0.3, 0.7) * stay)
        legs = {
            "sale": [Leg(arrive, (1, 0, 0))], "rent": [Leg(arrive, (0, 1, 0))], "land": [Leg(arrive, (0, 0, 1))],
            "rent→sale": [Leg(arrive, (0, 1, 0)), Leg(switch, (0.85, 0.15, 0))],
            "sale→land": [Leg(arrive, (1, 0, 0)), Leg(switch, (0.15, 0, 0.85))],
            "sale+land later": [Leg(arrive, (1, 0, 0)), Leg(switch, (0.5, 0, 0.5))],
            "sale+rent": [Leg(arrive, (0.55, 0.45, 0))], "rent+land": [Leg(arrive, (0, 0.6, 0.4))],
        }[story]
        wants = {m for leg in legs for m in range(3) if leg.mix[m] > 0}
        return SimCustomer(
            code=f"c-{i:05d}", arrive=arrive, leave=min(arrive + stay, self.days), story=story, legs=legs,
            visits_a_week=float(np.clip(rng.lognormal(math.log(2.2), 0.5), 0.5, 9)),
            choosy=float(rng.uniform(0.5, 1.3)), serious=float(rng.beta(1.2, 4.0)), chatty=bool(rng.random() < 0.4),
            sale=self._sale_taste(cat) if 0 in wants else None, rent=self._rent_taste(cat) if 1 in wants else None,
            land=self._land_taste(cat) if 2 in wants else None,
            idio=rng.normal(0, 0.6, len(cat.units)).astype(np.float32))

    def _sale_taste(self, cat: Catalog) -> SaleTaste:
        rng = self.rng
        kinds = ["apartment_2br", "apartment_3br", "duplex", "townhouse"]
        main = kinds[int(rng.choice(4, p=[0.32, 0.38, 0.15, 0.15]))]
        types = {main} | ({kinds[min(kinds.index(main) + 1, 3)]} if rng.random() < 0.35 else set())
        prices = cat.price[cat.of_market[0]][cat.types[cat.of_market[0]] == main]
        return SaleTaste(types=frozenset(types), budget=int(round(np.median(prices) * rng.lognormal(0, 0.22), -5)),
                         garden=float(rng.choice([-0.3, 0.0, 0.6, 1.2], p=[0.15, 0.35, 0.3, 0.2])),
                         view=str(rng.choice(["garden", "pool"])) if rng.random() < 0.35 else None,
                         high_floor=bool(rng.random() < 0.5) if rng.random() < 0.4 else None,
                         ready_now=bool(rng.random() < 0.3))

    def _rent_taste(self, cat: Catalog) -> RentTaste:
        rng = self.rng
        main = "apartment_2br" if rng.random() < 0.6 else "apartment_3br"
        prices = cat.price[cat.of_market[1]][cat.types[cat.of_market[1]] == main]
        furn = [f.value for f in Furnishing]
        return RentTaste(types=frozenset({main}), rent_max=int(round(np.median(prices) * rng.lognormal(0, 0.2), -2)),
                         furnishing=str(rng.choice(furn)) if rng.random() < 0.6 else None)

    def _land_taste(self, cat: Catalog) -> LandTaste:
        rng = self.rng
        uses = [u.value for u in LandUse]
        main = uses[int(rng.choice(4, p=[0.55, 0.20, 0.10, 0.15]))]
        area = float(rng.uniform(320, 950))
        per_m2 = float(np.median(cat.price[cat.of_market[2]] / cat.area[cat.of_market[2]]))
        return LandTaste(uses=frozenset({main} | ({"mixed"} if main in ("residential", "commercial")
                                                  and rng.random() < 0.3 else set())),
                         budget=int(round(area * per_m2 * rng.lognormal(0, 0.2), -4)), area=area,
                         full_utilities=bool(rng.random() < 0.45))

    # ---------------------------------------------------------------- the run
    def run(self) -> SimWorld:
        rng = self.rng
        cat = Catalog(make_catalog(rng))
        customers = [self._customer(i, cat) for i in range(self.n_customers)]
        w = SimWorld(seed=self.seed, days=self.days, catalog=cat, customers=customers, events=EventLog(), prefs=[],
                     chat=[], filters=[], favorites=[], bookings=[], purchases=[])
        heat = np.zeros(len(cat.units))                         # opens lately (fades by a fifth a day)
        opened: dict[int, list[int]] = {}                       # a customer's units opened, newest last
        rejected: dict[int, set[int]] = {}
        saved: dict[int, set[int]] = {}
        booked: dict[int, set[int]] = {}
        stated: dict[int, set[PreferenceField]] = {}
        chatted: dict[int, set[int]] = {}                       # markets they already talked to Daleel about
        for day in range(self.days):
            on = np.flatnonzero(np.isinf(cat.gone) & (cat.listed <= day))
            for i in on:                                        # sold / rented overnight to people outside the site
                if rng.random() < OUTSIDE_GONE[MARKETS[cat.market[i]]]:
                    cat.gone[i] = day
            heat *= 0.8
            for c, cust in enumerate(customers):
                if cust.done or not cust.arrive <= day < cust.leave:
                    continue
                if rng.random() >= cust.visits_a_week / 7 and day != cust.arrive:
                    continue
                t = day + float(rng.uniform(0.35, 0.95))         # daytime, Cairo-ish
                mix = np.array(cust.mix(day))
                mix[list(cust.settled)] = 0
                if mix.sum() == 0:                              # rented now, buying later: nothing to do today
                    continue
                m = int(rng.choice(3, p=mix / mix.sum()))
                if cust.chatty and (m not in chatted.setdefault(c, set()) or rng.random() < 0.12):
                    chatted[c].add(m)
                    self._chat(w, c, m, t, rejected.setdefault(c, set()), stated.setdefault(c, set()))
                self._visit(w, c, m, t + 0.01, heat, opened.setdefault(c, []), rejected.setdefault(c, set()),
                            saved.setdefault(c, set()), booked.setdefault(c, set()))
        return w

    def _chat(self, w: SimWorld, c: int, m: int, t: float, rejected: set[int], stated: set[PreferenceField]) -> None:
        """A talk with Daleel about market m: the search, what they say, the units shown and their verdicts."""
        rng, cat, cust = self.rng, w.catalog, w.customers[c]
        w.events.add(c, InteractionKind.SEARCH, t, market=m)
        for f, value in self._said(cust, m):
            if f not in stated and rng.random() < 0.55:
                stated.add(f)
                w.prefs.append(StatedPref(c, f, value, t))
        avail = cat.available(m, t)
        if len(avail) == 0:
            return
        u = _utility(cust, m, cat, avail)
        for j in np.argsort(-(u + rng.normal(0, 0.6, len(avail))))[:4]:
            unit, uj = int(avail[j]), float(u[j])
            if unit in rejected:
                continue
            fb, why = UnitFeedback.SHOWN, FeedbackReason.NONE
            if uj > 2.8 and rng.random() < 0.5:
                fb = UnitFeedback.LIKED
            elif uj < 1.0 and rng.random() < 0.45:
                fb, why = UnitFeedback.REJECTED, self._why_not(cust, m, unit, cat)
                rejected.add(unit)
            w.chat.append(ChatUnit(c, unit, fb, why, t + 0.001))

    def _said(self, cust: SimCustomer, m: int) -> list[tuple[PreferenceField, str]]:
        """What a customer may tell Daleel about market m — as the CRM keeps it today (land needs are not kept; a
        rent is never saved as a budget), with a slip now and then."""
        rng = self.rng
        if m == 0 and cust.sale is not None:
            s = cust.sale
            kind = sorted(s.types)[0] if rng.random() > 0.1 else str(rng.choice(["apartment_2br", "duplex"]))
            out = [(PreferenceField.BUDGET_TOTAL, str(int(round(s.budget * rng.normal(1, 0.05), -5)))),
                   (PreferenceField.UNIT_TYPE, kind)]
            if s.garden >= 0.6:
                out.append((PreferenceField.GARDEN_REQUIRED, "true"))
            if s.ready_now:
                out.append((PreferenceField.READY_NOW, "true"))
            if s.view:
                out.append((PreferenceField.VIEW, s.view))
            return out
        if m == 1 and cust.rent is not None:
            return [(PreferenceField.UNIT_TYPE, sorted(cust.rent.types)[0])]
        return []

    def _why_not(self, cust: SimCustomer, m: int, unit: int, cat: Catalog) -> FeedbackReason:
        budget = (cust.sale.budget if m == 0 and cust.sale else cust.rent.rent_max if m == 1 and cust.rent
                  else cust.land.budget if cust.land else 0)
        if budget and cat.price[unit] > 1.05 * budget:
            return FeedbackReason.PRICE
        return [FeedbackReason.AREA, FeedbackReason.VIEW, FeedbackReason.OTHER][int(self.rng.integers(0, 3))]

    def _visit(self, w: SimWorld, c: int, m: int, t: float, heat: np.ndarray, opened: list[int],
               rejected: set[int], saved: set[int], booked: set[int]) -> None:
        """One visit: a slate of cards from market m, what they look at, open, keep, ask about or book."""
        rng, cat, cust = self.rng, w.catalog, w.customers[c]
        avail = cat.available(m, t)
        if len(avail) == 0:
            return
        u = _utility(cust, m, cat, avail)
        u[np.isin(avail, list(rejected))] = -9.0
        where = {int(x): j for j, x in enumerate(avail)}
        slate: list[int] = []

        def take(units: list[int] | np.ndarray, n: int) -> None:
            for x in units:
                if len(slate) >= SLATE or n <= 0:
                    return
                if int(x) not in slate:
                    slate.append(int(x))
                    n -= 1

        search = avail[np.argsort(-(u + rng.normal(0, 0.9, len(avail))))]       # the site's search, imperfect
        take(search, 3)
        take([x for x in reversed(opened[-6:]) if x in where and rng.random() < 0.5], 2)   # "كمّل من حيث وقفت"
        take(avail[np.argsort(-(heat[avail] + rng.random(len(avail)) * 0.01))], 2)          # the most wanted lately
        take(search[3:], 3)
        take(rng.permutation(avail), SLATE)
        if m == 0 and cust.sale is not None and rng.random() < 0.35:
            s = cust.sale
            w.filters.append(FilterUse(c, t, {"type": sorted(s.types)[0],
                                              "price_max": int(round(s.budget * rng.normal(1.05, 0.08), -5)),
                                              **({"garden": True} if s.garden >= 0.6 else {}),
                                              **({"ready": True} if s.ready_now else {})}))
            w.events.add(c, InteractionKind.FILTER, t)
        for pos, unit in enumerate(slate):
            if rng.random() >= 1 / (1 + LOOK_DECAY * pos):
                continue
            tt = t + 0.0005 * pos
            w.events.add(c, InteractionKind.IMPRESSION, tt, unit=unit, position=pos)
            uj = float(u[where[unit]])
            if rng.random() >= _sigmoid((uj - CLICK_AT) / cust.choosy):
                continue
            heat[unit] += 1
            opened.append(unit)
            w.events.add(c, InteractionKind.CLICK, tt + 0.0001, unit=unit, position=pos)
            w.events.add(c, InteractionKind.VIEW, tt + 0.0002, unit=unit)
            seconds = float(np.clip(math.exp(3.2 + 0.55 * uj + rng.normal(0, 0.45)), 2, 900))
            w.events.add(c, InteractionKind.DWELL, tt + 0.0003, unit=unit, value=round(seconds))
            if unit not in saved and rng.random() < _sigmoid(2.2 * (uj - 2.8)):
                saved.add(unit)
                w.events.add(c, InteractionKind.FAVORITE, tt + 0.0004, unit=unit)
                w.favorites.append(Visit(c, unit, tt + 0.0004))
            if cust.chatty and rng.random() < 0.25 * _sigmoid(2 * (uj - 1.8)):
                w.events.add(c, InteractionKind.ASK_DALEEL, tt + 0.0005, unit=unit)
            if unit not in booked and rng.random() < 0.12 * cust.serious * _sigmoid(2.5 * (uj - 2.6)):
                booked.add(unit)
                w.bookings.append(Visit(c, unit, tt + 0.0006))
                if rng.random() < 0.3:                  # the viewing went well: off the shelf tonight, a deal later
                    cat.gone[unit] = min(cat.gone[unit], float(day_of(tt) + 1))
                    w.purchases.append(Visit(c, unit, tt + float(rng.uniform(2, 12))))
                    cust.settled.add(m)
                    later = {k for leg in cust.legs for k in range(3) if leg.mix[k] > 0}
                    cust.done = later <= cust.settled           # renting now and buying later: keeps coming
                    return
