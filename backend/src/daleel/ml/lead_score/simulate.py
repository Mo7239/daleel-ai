"""A synthetic property market to learn the lead score from (batch L1).

There are no real sales to learn from yet, so this makes a market that behaves like one — not a table of random
numbers. Every customer has things the model never sees:

    seriousness   how ready they really are to buy (0–1)
    segment       family · investor · luxury · first home · browser (looks a lot, rarely buys) · referral (sent by
                  someone, barely uses the site, often buys)
    budget        what they can really pay, set against the real price list (some can afford nothing on it)
    timeline      when they really mean to buy, in months
    engagement    how much they use the site at all — on purpose NOT the same thing as seriousness

and walks a journey, a day at a time: browsing → comparing → a shortlist → a viewing → haggling → a purchase, or
silence. What they do on a day (units opened, time on them, hearts, shares, "اسأل دليل", filters, chats by text or
voice, Daleel looking up prices and payment plans, what they tell Daleel, viewings booked / attended / missed,
requests to the team, offers opened) comes out of the stage they are in, with noise. Only those traces reach the
model, through the same history records the database will give it.

What makes it hard on purpose, as the real thing is:
    few buy (about 1 in 20 customers, far fewer per week), heavy browsers who never buy, referrals who buy quietly,
    no-shows, preferences never said, weekends busier than weekdays, two marketing pushes, a team that is sometimes
    slow (a request left waiting cools a buyer), units that sell out under a customer (bought by someone else; a new
    phase relists similar ones later, a little dearer), prices creeping up month by month.

The same seed always makes the same market. `hidden` keeps, for every lead and day, the stage and the seriousness —
never shown to the model; the training report uses it to estimate how well anything could possibly do (a ceiling).
"""
from __future__ import annotations

import math
import random
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from daleel.domain.enums import BookingStatus, HandoffReason, InteractionKind, PreferenceField

from .history import ChatTurn, LeadHistory, OfferTouch, Pref, Purchase, Request, ToolUse, Touch, Viewing
from .shelf import Shelf, ShelfUnit

DAY = timedelta(days=1)

# stages of the journey
BROWSING, COMPARING, SHORTLIST, VIEWING, HAGGLING, BOUGHT, GONE = range(7)


@dataclass(frozen=True)
class Segment:
    key: str
    share: float
    types: dict[str, float]                 # what they look for
    budget_q: tuple[float, float]           # where their budget sits among the prices of that type (quantiles)
    seriousness: tuple[float, float]        # Beta(a, b)
    engagement: float                       # chance of being on the site on a given day, at the start
    chatty: float                           # how much they talk to Daleel
    voice: float                            # of their messages, by voice
    tells_budget: float                     # chance they ever say their budget
    timeline: tuple[int, int]               # months, really
    investor: float                         # chance the purpose is investment
    shares: float                           # sends units to someone (a family decides together)


SEGMENTS: tuple[Segment, ...] = (
    Segment("family", 0.24, {"apartment_3br": .55, "townhouse": .25, "duplex": .20}, (.25, .85), (2.2, 3.0),
            .30, .55, .10, .55, (1, 9), .05, .25),
    Segment("investor", 0.16, {"apartment_2br": .65, "apartment_3br": .35}, (.10, .65), (2.4, 2.6),
            .22, .70, .03, .80, (1, 6), .90, .04),
    Segment("luxury", 0.08, {"duplex": .45, "townhouse": .55}, (.55, 1.10), (2.0, 2.6), .18, .35, .20, .35,
            (2, 12), .20, .12),
    Segment("first_home", 0.20, {"apartment_2br": .75, "apartment_3br": .25}, (-.10, .60), (2.0, 3.0),
            .34, .60, .12, .60, (2, 14), .03, .18),
    Segment("browser", 0.24, {"apartment_2br": .35, "apartment_3br": .30, "duplex": .15, "townhouse": .20},
            (-.10, 1.00), (0.6, 9.0), .55, .45, .08, .25, (6, 30), .15, .08),
    Segment("referral", 0.08, {"apartment_3br": .45, "townhouse": .30, "apartment_2br": .25}, (.30, .95),
            (3.0, 2.0), .06, .15, .05, .40, (1, 8), .10, .02),
)


@dataclass
class Hidden:
    """What the model never sees about one lead (for the report's ceiling only)."""
    segment: str
    seriousness: float
    budget: float
    timeline: int
    first_day: datetime
    unit_type: str
    stage_by_day: bytearray = field(default_factory=bytearray)   # the stage on each day from sign-up


@dataclass
class Market:
    start: datetime
    end: datetime
    shelf: Shelf
    leads: list[LeadHistory]
    hidden: dict[str, Hidden]

    def stage_at(self, lead: str, at: datetime) -> int:
        """The lead's hidden stage on the day of `at` (-1 before they signed up)."""
        h = self.hidden[lead]
        i = (_day(at) - h.first_day).days
        return h.stage_by_day[i] if 0 <= i < len(h.stage_by_day) else (h.stage_by_day[-1] if h.stage_by_day else -1)


class _Customer:
    """One customer's hidden life, a day at a time."""

    def __init__(self, sim: Simulator, n: int, day: datetime) -> None:
        r = sim.rnd
        self.sim = sim
        self.seg = r.choices(SEGMENTS, weights=[s.share for s in SEGMENTS])[0]
        seg = self.seg
        self.serious = r.betavariate(*seg.seriousness)
        self.unit_type = r.choices(list(seg.types), weights=list(seg.types.values()))[0]
        q = r.uniform(*seg.budget_q)
        prices = sim.price_quantiles.get(self.unit_type) or sim.price_quantiles["*"]
        self.budget = _quantile(prices, q) * math.exp(r.gauss(0, 0.08))
        self.timeline = r.randint(*seg.timeline)
        self.engage = seg.engagement * math.exp(r.gauss(0, 0.35))
        self.chatty = min(0.95, seg.chatty * math.exp(r.gauss(0, 0.3)))
        self.stage = BROWSING
        self.shortlist: list[str] = []
        self.idle = 0                                      # days since their last action
        self.conversation = 0
        self.slot: Viewing | None = None
        self.waiting_since: datetime | None = None         # a request not taken yet
        self.cooled = 0.0                                  # a slow team's effect, fades
        self.said: set[PreferenceField] = set()
        self.history = LeadHistory(lead=f"SIM-{n:05d}", signed_up_at=day + timedelta(minutes=r.randint(480, 1380)))
        self.hidden = Hidden(seg.key, self.serious, self.budget, self.timeline, day, self.unit_type)

    # ------------------------------------------------------------------------------------------------ a day
    def live(self, day: datetime) -> None:
        r, sim = self.sim.rnd, self.sim
        self.hidden.stage_by_day.append(self.stage)
        if self.stage in (BOUGHT, GONE):
            if self.stage == GONE and r.random() < 0.002:  # now and then a quiet one comes back
                self.stage, self.idle = COMPARING, 0
            return
        weekend = day.weekday() in (4, 5)                  # Friday, Saturday
        fits = sim.fitting_units(day, self.budget, self.unit_type)
        self.shortlist = [c for c in self.shortlist if sim.available(c, day)]

        # a referral rarely uses the site: they buy through whoever sent them
        if self.seg.key == "referral" and fits and r.random() < 0.0010 * (0.5 + self.serious) * self._urgency():
            self._buy(day, r.choice(fits))
            return

        # on the site today?
        p_active = self.engage * (1.35 if weekend else 1.0) * (0.55 + 0.25 * self.stage) * sim.campaign(day)
        p_active *= math.exp(-self.idle / 40)
        active = r.random() < min(0.9, p_active)
        if active:
            self.idle = 0
            self._session(day, fits)
        else:
            self.idle += 1

        self._move(day, fits)
        self._service(day)

    def _urgency(self) -> float:
        return 1.6 if self.timeline <= 2 else 1.2 if self.timeline <= 4 else 0.8 if self.timeline <= 9 else 0.35

    def _at(self, day: datetime) -> datetime:
        hour = self.sim.rnd.choices(range(8, 24), weights=[1, 1, 2, 2, 2, 2, 2, 2, 3, 3, 4, 5, 5, 4, 3, 2])[0]
        return day + timedelta(hours=hour, minutes=self.sim.rnd.randint(0, 59))

    def _session(self, day: datetime, fits: list[str]) -> None:
        r, h, sim = self.sim.rnd, self.history, self.sim
        t = self._at(day)
        if r.random() < (0.40 if self.stage <= COMPARING else 0.18) * (1.3 - 0.6 * self.serious):
            h.touches.append(Touch(t, InteractionKind.FILTER))
        n_views = 1 + _poisson(r, 1.2 + 0.9 * self.stage)
        for _ in range(n_views):
            t += timedelta(seconds=r.randint(20, 240))
            if self.shortlist and r.random() < 0.65:
                unit = r.choice(self.shortlist)
            elif fits and r.random() < 0.7:
                unit = r.choice(fits)
            else:
                found = sim.any_unit(day)
                if found is None:
                    continue
                unit = found
            h.touches.append(Touch(t, InteractionKind.CLICK, unit))
            keen = unit in self.shortlist
            h.touches.append(Touch(t, InteractionKind.DWELL, unit, round(r.lognormvariate(3.6 + 0.7 * keen, 0.6), 1)))
            if r.random() < (0.03 + 0.10 * (self.stage >= COMPARING) + 0.12 * keen) * (0.6 + self.serious):
                h.touches.append(Touch(t, InteractionKind.FAVORITE, unit))
                if r.random() < 0.15:
                    h.touches.append(Touch(t + timedelta(days=r.randint(1, 9)), InteractionKind.UNFAVORITE, unit))
            if r.random() < self.seg.shares * (0.4 + keen):
                h.touches.append(Touch(t, InteractionKind.SHARE, unit))
            if r.random() < (0.02 + 0.05 * self.stage * self.chatty) * (0.3 + 1.4 * self.serious):
                h.touches.append(Touch(t, InteractionKind.ASK_DALEEL, unit))
        # a talk with Daleel
        if r.random() < self.chatty * (0.25 + 0.12 * self.stage):
            self.conversation += 1
            conv = f"{h.lead}-c{self.conversation}"
            voice = r.random() < self.seg.voice
            for _ in range(1 + _poisson(r, 2.0 + 1.2 * self.stage)):
                t += timedelta(seconds=r.randint(15, 120))
                h.chats.append(ChatTurn(t, conv, voice and r.random() < 0.8))
            if self.stage >= COMPARING and r.random() < 0.45:
                h.tools.append(ToolUse(t, "get_unit_price"))
            if self.stage >= SHORTLIST and r.random() < 0.40 * (0.15 + 1.3 * self.serious):
                h.tools.append(ToolUse(t, "get_payment_plans"))
            self._tell(t)
            if r.random() < 0.012:
                self._request(t, HandoffReason.HUMAN_REQUESTED)

    def _tell(self, t: datetime) -> None:
        """What the customer tells Daleel in a talk (each thing once, some never)."""
        r, h = self.sim.rnd, self.history
        if PreferenceField.UNIT_TYPE not in self.said and r.random() < 0.55:
            self.said.add(PreferenceField.UNIT_TYPE)
            h.prefs.append(Pref(t, PreferenceField.UNIT_TYPE, self.unit_type))
        says_budget = self.seg.tells_budget * (0.15 + 1.0 * self.serious)       # the serious say it more
        if PreferenceField.BUDGET_TOTAL not in self.said and r.random() < says_budget:
            self.said.add(PreferenceField.BUDGET_TOTAL)
            said = self.budget * math.exp(r.gauss(-0.05, 0.10))         # people round, and shade it down a little
            h.prefs.append(Pref(t, PreferenceField.BUDGET_TOTAL, str(int(round(said, -5)))))
        if PreferenceField.PURCHASE_TIMELINE not in self.said and r.random() < 0.15 + 0.45 * self.serious:
            self.said.add(PreferenceField.PURCHASE_TIMELINE)
            months = max(0, self.timeline + r.choice((-1, 0, 0, 0, 1, 2)))  # roughly what they mean
            h.prefs.append(Pref(t, PreferenceField.PURCHASE_TIMELINE, str(months)))
        if PreferenceField.PURPOSE not in self.said and r.random() < 0.25:
            self.said.add(PreferenceField.PURPOSE)
            purpose = "investment" if r.random() < self.seg.investor else "residence"
            h.prefs.append(Pref(t, PreferenceField.PURPOSE, purpose))

    def _request(self, t: datetime, reason: HandoffReason) -> None:
        sim = self.sim
        claim = t + sim.claim_delay(t)
        self.history.requests.append(Request(t, reason, claim))
        if claim - t > timedelta(hours=24):
            self.cooled = max(self.cooled, 0.45)            # left waiting a day: they cool off

    # ------------------------------------------------------------------------------------------------ the journey
    def _move(self, day: datetime, fits: list[str]) -> None:
        r, s = self.sim.rnd, self.serious
        fit = 1.0 if fits else 0.15                         # nothing in budget: they rarely move on
        urgent = self._urgency()
        warm = 1.0 - self.cooled
        self.cooled *= 0.97
        if self.stage == BROWSING and r.random() < (0.02 + 0.10 * s) * urgent:
            self.stage = COMPARING
        elif self.stage == COMPARING and r.random() < (0.01 + 0.09 * s) * fit * urgent:
            self.stage = SHORTLIST
            some = self.sim.any_unit(day)
            pool = fits or ([some] if some else [])
            self.shortlist = r.sample(pool, min(len(pool), r.randint(1, 3)))
        elif self.stage == SHORTLIST:
            if not self.shortlist:
                self.stage = COMPARING
            elif r.random() < (0.008 + 0.11 * s * s) * urgent * warm:
                self._book(day)
        elif self.stage == VIEWING and self.slot is not None and day >= _day(self.slot.slot_at):
            self._view(day)
        elif self.stage == HAGGLING:
            if not self.shortlist:
                self.stage = SHORTLIST if fits else COMPARING
            elif r.random() < (0.02 + 0.16 * s) * urgent * fit * warm:
                self._buy(day, r.choice(self.shortlist))
                return
            elif r.random() < 0.05:
                self._request(self._at(day), HandoffReason.DISCOUNT_REQUEST)
            elif r.random() < 0.012:
                self.stage = SHORTLIST                       # not this one after all
        # silence: the less serious, and the longer quiet, the likelier they are gone
        quit_p = (0.001 + 0.007 * (1 - s)) * (1 + self.idle / 18) * (1.6 if not fits else 1.0)
        if self.stage not in (VIEWING, HAGGLING) and r.random() < quit_p:
            self.stage = GONE

    def _book(self, day: datetime) -> None:
        r = self.sim.rnd
        booked = self._at(day)
        slot = (day + timedelta(days=r.randint(1, 6))).replace(hour=r.choice((11, 13, 15, 17)))
        unit = r.choice(self.shortlist)
        if r.random() < 0.10 + 0.15 * (1 - self.serious):    # cancelled before the day
            gone = booked + (slot - booked) * r.uniform(0.2, 0.9)
            self.history.viewings.append(Viewing(booked, slot, BookingStatus.CANCELLED, cancelled_at=gone, unit=unit))
            return
        self.slot = Viewing(booked, slot, BookingStatus.BOOKED, unit=unit)
        self.stage = VIEWING

    def _view(self, day: datetime) -> None:
        r, v = self.sim.rnd, self.slot
        assert v is not None
        came = r.random() < 0.35 + 0.6 * self.serious
        marked = v.slot_at + timedelta(hours=r.uniform(1, 30))
        self.history.viewings.append(Viewing(v.booked_at, v.slot_at, BookingStatus.COMPLETED if came
                                             else BookingStatus.NO_SHOW, marked_at=marked, unit=v.unit))
        self.slot = None
        if came:
            self.idle = 0
            self.stage = HAGGLING if r.random() < 0.2 + 0.75 * self.serious else COMPARING
        else:
            self.stage = SHORTLIST if r.random() < 0.4 else COMPARING

    def _buy(self, day: datetime, unit: str) -> None:
        r = self.sim.rnd
        t = self._at(day)
        self.history.purchases.append(Purchase(t, unit, sold=r.random() < 0.6))
        self.sim.take(unit, t)
        self.stage = BOUGHT

    def _service(self, day: datetime) -> None:
        """Offers the team sends everyone now and then; opened more by those further along."""
        r, sim = self.sim.rnd, self.sim
        if day in sim.offer_days:
            sent = day + timedelta(hours=10)
            p = (0.04 + 0.08 * self.stage * self.serious) * math.exp(-self.idle / 30)
            opened = sent + timedelta(hours=r.uniform(0.5, 60)) if r.random() < p else None
            self.history.offers.append(OfferTouch(sent, opened))


class Simulator:
    """`Simulator(units, seed).run(customers, days)` → a Market."""

    def __init__(self, units: list[tuple[str, str, int]], seed: int = 7, start: datetime | None = None,
                 phases: int = 3) -> None:
        self.rnd = random.Random(seed)
        self.start = start or datetime(2026, 1, 3, tzinfo=UTC)
        # a developer with several phases like this one: the price list `phases` times, each copy's prices a little
        # apart (one compound's 200 units would sell out under 12,000 customers in months)
        units = [(f"{c}#{k}" if k else c, t, int(round(p * self.rnd.uniform(0.95, 1.05), -4)) if k else p)
                 for k in range(phases) for c, t, p in units]
        self.base = units                                       # (code, type, price) of the price list
        self._units: dict[str, ShelfUnit] = {c: ShelfUnit(c, t, p, self.start - DAY) for c, t, p in units}
        self._relist: list[tuple[datetime, ShelfUnit]] = []
        self.price_quantiles = _quantiles(units)
        self.offer_days: set[datetime] = set()
        self._pushes: list[tuple[datetime, datetime]] = []
        self._cache: dict[str, tuple[list[float], list[str]]] = {}
        self._cache_day: datetime | None = None
        self._dirty = True

    # ------------------------------------------------------------------------------------------------ the shelf
    def available(self, code: str, day: datetime) -> bool:
        u = self._units.get(code)
        return u is not None and u.gone_at is None and u.listed_at <= day + DAY

    def _live(self, day: datetime) -> dict[str, tuple[list[float], list[str]]]:
        """The units on sale that day, by type, by price (cached until a day passes or a unit is taken)."""
        if self._cache_day != day or self._dirty:
            by: dict[str, list[tuple[float, str]]] = {}
            for c, u in self._units.items():
                if u.gone_at is None and u.listed_at <= day + DAY:
                    by.setdefault(u.unit_type, []).append((float(u.price), c))
                    by.setdefault("*", []).append((float(u.price), c))
            self._cache = {t: ([p for p, _ in sorted(v)], [c for _, c in sorted(v)]) for t, v in by.items()}
            self._cache_day, self._dirty = day, False
        return self._cache

    def fitting_units(self, day: datetime, budget: float, unit_type: str) -> list[str]:
        prices, codes = self._live(day).get(unit_type, ([], []))
        return codes[:bisect_right(prices, budget * 1.05)]

    def any_unit(self, day: datetime) -> str | None:
        _, codes = self._live(day).get("*", ([], []))
        return self.rnd.choice(codes) if codes else None

    def take(self, code: str, t: datetime) -> None:
        u = self._units[code]
        self._units[code] = ShelfUnit(u.code, u.unit_type, u.price, u.listed_at, t)
        self._dirty = True
        # a new phase lists a similar unit later, a little dearer (about 1% a month)
        later = t + timedelta(days=self.rnd.randint(30, 100))
        months = (later - self.start).days / 30
        n = sum(1 for c in self._units if c.startswith(code.split("~")[0]))
        relisted = ShelfUnit(f"{code.split('~')[0]}~{n}", u.unit_type, int(u.price * (1 + 0.01 * months)), later)
        self._units[relisted.code] = relisted

    def campaign(self, day: datetime) -> float:
        return 1.5 if any(a <= day < b for a, b in self._pushes) else 1.0

    def claim_delay(self, t: datetime) -> timedelta:
        """How long the team takes to take a request: usually an hour or two, sometimes a day or more."""
        r = self.rnd
        slow = 2.2 if t.weekday() in (4, 5) or t.hour >= 21 else 1.0
        hours = r.lognormvariate(math.log(1.3), 0.8) * slow
        if r.random() < 0.10:
            hours += r.uniform(18, 60)
        return timedelta(hours=hours)

    # ------------------------------------------------------------------------------------------------ the run
    def run(self, customers: int = 8000, days: int = 270) -> Market:
        r = self.rnd
        end = self.start + days * DAY
        self._pushes = [(self.start + timedelta(days=d), self.start + timedelta(days=d + 14))
                        for d in (r.randint(40, 70), r.randint(160, 200))]
        self.offer_days = {self.start + timedelta(days=d) for d in range(10, days, 14)}
        weights = [(1.4 if (self.start + d * DAY).weekday() in (4, 5) else 1.0) * self.campaign(self.start + d * DAY)
                   for d in range(days)]
        per_day = customers / sum(weights)
        people: list[_Customer] = []
        for d in range(days):
            day = self.start + d * DAY
            for _ in range(_poisson(r, per_day * weights[d])):
                people.append(_Customer(self, len(people), day))
            for c in people:
                if c.history.signed_up_at < day + DAY:
                    c.live(day)
        shelf = Shelf(list(self._units.values()))
        leads = [c.history.sort() for c in people]
        return Market(self.start, end, shelf, leads, {c.history.lead: c.hidden for c in people})


# ------------------------------------------------------------------------------------------------ helpers
def _poisson(r: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    k, p, limit = 0, 1.0, math.exp(-lam)
    while True:
        p *= r.random()
        if p <= limit:
            return k
        k += 1


def _day(t: datetime) -> datetime:
    return t.replace(hour=0, minute=0, second=0, microsecond=0)


def _quantiles(units: list[tuple[str, str, int]]) -> dict[str, list[float]]:
    by: dict[str, list[float]] = {"*": []}
    for _, t, p in units:
        by.setdefault(t, []).append(float(p))
        by["*"].append(float(p))
    return {k: sorted(v) for k, v in by.items() if v}


def _quantile(sorted_prices: list[float], q: float) -> float:
    """q may go under 0 or over 1: under the cheapest / over the dearest, by that much of the spread."""
    lo, hi = sorted_prices[0], sorted_prices[-1]
    if q <= 0:
        return lo * (1 + q)
    if q >= 1:
        return hi * q
    i = q * (len(sorted_prices) - 1)
    a = int(i)
    b = min(a + 1, len(sorted_prices) - 1)
    return sorted_prices[a] + (sorted_prices[b] - sorted_prices[a]) * (i - a)


def demo_units(seed: int = 1) -> list[tuple[str, str, int]]:
    """A price list like Daleel's (for tests, or a machine without the database): 200 units."""
    r = random.Random(seed)
    plan = (("apartment_2br", 70, 4_200_000, 7_200_000), ("apartment_3br", 80, 6_000_000, 10_500_000),
            ("duplex", 26, 9_500_000, 15_000_000), ("townhouse", 24, 10_500_000, 18_000_000))
    out = []
    for t, n, lo, hi in plan:
        for i in range(n):
            out.append((f"{t[:2].upper()}-{i:03d}", t, int(round(r.uniform(lo, hi), -4))))
    return out
