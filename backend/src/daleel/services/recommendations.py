"""Recommendations (phase 1): where the numbers come from, and the places they are shown.

    home        the home page's rows, for the markets the customer is after (services/interest.py, batch R3):
                the market with half their attention or more gets the full set — مختارة ليك · شبه اللي عجبك ·
                على مقاس ميزانيتك · جاهزة للاستلام / الأقرب إتاحة · الأكتر مشاهدة — any other market they look at
                enough gets its own مختارة ليك and الأكتر مشاهدة; كمّل من حيث وقفت (any market) follows the first row.
                A row with nothing to say is left out; a unit is in two rows at most. A visitor (not signed in) gets
                the shared rows of every market, for sale first (most viewed, ready / free soonest).
    order       a units page's "الأنسب ليك" (for sale, for rent, land): the SAME units the filters found, in the
                customer's order — a filter is never overridden, nothing is hidden.
    similar     a unit page's "وحدات شبيهة": the closest units of its market (and, signed in, a little of the
                customer's taste).

The arithmetic is in services/recommender.py (pure, tested). This module reads the CRM and the events:
    the customer   stated preferences, units liked / rejected (and why), favorites, bookings, and their recent
                   behaviour (views, clicks, dwell, ask-Daleel, share, filters), each weighted by kind and by age
    everyone       popularity of the last days and item-item co-occurrence — shared, cached `cache_s` seconds
Only AVAILABLE units are ever recommended (CatalogService.browse: the same rule as the units page and the agent).
"""
from __future__ import annotations

import time
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import func, select

from daleel.core.clock import Clock
from daleel.core.config import RecoSettings
from daleel.db.models import (
    Booking,
    Building,
    Favorite,
    InteractionEvent,
    Lead,
    LeadUnit,
    Phase,
    Project,
    Unit,
    ViewingSlot,
)
from daleel.db.session import Database
from daleel.domain.arabic_time import MONTHS
from daleel.domain.catalog import UnitDetails, UnitSearch
from daleel.domain.enums import (
    BookingStatus,
    FeedbackReason,
    Furnishing,
    InteractionKind,
    LandUse,
    Market,
    PreferenceField,
    UnitFeedback,
)
from daleel.domain.places import FURNISHING_AR, LAND_USE_AR
from daleel.services.cards import CardBuilder, UnitCard
from daleel.services.catalog import CatalogService, Shelf
from daleel.services.interest import MARKETS, MarketMix, Touch, mix, plan
from daleel.services.recommender import (
    EMPTY,
    FilterUse,
    Item,
    Liked,
    Profile,
    Scored,
    Shared,
    Signal,
    age_days,
    amount_ar,
    cooccurrence,
    decay,
    most_similar_liked,
    popularity,
    rank,
    score,
    similarity,
    under_budget,
)

# how much one action says about a customer's taste (before it fades with age)
KIND_WEIGHT = {InteractionKind.VIEW: 1.0, InteractionKind.CLICK: 1.0, InteractionKind.FAVORITE: 3.0,
               InteractionKind.ASK_DALEEL: 2.0, InteractionKind.SHARE: 2.0}
LONG_DWELL_S = 60                    # on a unit page this long = real interest
DWELL_WEIGHT, SHORT_DWELL_WEIGHT = 1.5, 0.3
LIKED_WEIGHT, BOOKED_WEIGHT, FILTER_WEIGHT = 3.0, 4.0, 1.5
POPULAR_WEIGHT = {InteractionKind.VIEW: 1.0, InteractionKind.CLICK: 1.0, InteractionKind.FAVORITE: 3.0,
                  InteractionKind.ASK_DALEEL: 1.0, InteractionKind.SHARE: 1.0}
POPULAR_BOOKING = 4.0
BUDGET_FLOOR = 0.7                  # "على مقاس ميزانيتك": from 70% of the budget up to it
SHOWN_WEIGHT = 1.0                  # Daleel showed it in the chat: the customer asked for that market (the LLM's call)
SEARCH_WEIGHT = 4.0                 # Daleel searched a market for them: they SAID they want it (as much as a booking)
_LIVE = (BookingStatus.BOOKED, BookingStatus.COMPLETED)


# ---------------------------------------------------------------------------------------------------- outputs
class RecommendedCard(BaseModel):
    """One recommended unit: its card, and why (shown under the card)."""
    card: UnitCard
    reason_ar: str | None              # the strongest reason ("في حدود ميزانيتك (9 مليون)")
    reasons_ar: list[str]              # up to two
    score: int                         # 0..100 (kept for the page's tracking and phase 2's comparisons)


class HomeRow(BaseModel):
    key: str                           # unique on the page: "for_you", "popular_rent", "available_land", "continue"
    kind: str                          # what the row is: "for_you", "continue", "similar", "budget", "ready",
    #                                    "available" (a rental / a plot free now), "popular"
    market: Market | None              # whose units it holds (None: "continue", any market)
    title_ar: str
    cards: list[RecommendedCard]


class HomeOut(BaseModel):
    """Output: GET /recommendations/home."""
    personalized: bool                 # false for a visitor: the shared rows only
    rows: list[HomeRow]


class SimilarOut(BaseModel):
    """Output: GET /units/{code}/similar."""
    cards: list[RecommendedCard]


class InterestNote(BaseModel):
    """One thing that moved the market mix: what, which market, its weight before fading, when (and the unit)."""
    what: str                          # "click", "dwell", "favorite", "booked", "shown in chat", "searched in chat" ..
    market: Market
    weight: float
    at: datetime
    unit_code: str | None = None


class InterestOut(BaseModel):
    """Output: RecommendationService.interest — why the home page shows the markets it shows."""
    shares: dict[Market, float]        # each market's share of the faded attention (empty: nothing known)
    shown: list[tuple[Market, bool]]   # the markets the home page shows, in order, and whether in full
    notes: list[InterestNote]          # newest first


@dataclass(frozen=True, slots=True)
class _Customer:
    """The customer as the rows need them (beyond the score's Profile)."""
    profile: Profile
    recent: list[str]                  # units they opened, newest first
    booked: set[str]                   # upcoming viewings (left out of "مختارة ليك": they're in حجوزاتي)
    mix: MarketMix                     # which markets they are after (batch R3)
    notes: list[InterestNote]          # what the mix was made of (scripts/reco_why.py)


@dataclass(frozen=True, slots=True)
class _Market:
    """One market's available units, as the score needs them."""
    market: Market
    units: list[UnitDetails]
    items: dict[str, Item]


@dataclass(frozen=True, slots=True)
class _Row:
    kind: str
    market: Market | None
    title: str
    picks: list[Scored]

    @property
    def key(self) -> str:
        return self.kind if self.market in (None, Market.SALE) else f"{self.kind}_{self.market.value}"


POPULAR_AR = "الأكتر مشاهدة الأسبوع ده"
_AVAILABLE_AR = {Market.RENT: "أقرب شقق متاحة للسكن", Market.LAND: "أقرب أراضي متاحة"}


class RecommendationService:
    def __init__(self, db: Database, clock: Clock, catalog: CatalogService, cards: CardBuilder,
                 cfg: RecoSettings) -> None:
        self._db = db
        self._clock = clock
        self._catalog = catalog
        self._cards = cards
        self._cfg = cfg
        self._shared: tuple[float, Shared] | None = None

    # ------------------------------------------------------------------------------------------------ surfaces
    async def home(self, customer_id: uuid.UUID | None) -> HomeOut:
        markets = {m: shelf for m in MARKETS if (shelf := await self._market(m)).items}
        shared = await self.shared()
        n = self._cfg.row_size
        if customer_id is None:
            rows: list[_Row] = []
            for m, shelf in markets.items():
                mine = self._shared_within(shared, shelf)
                scored = {code: score(it, EMPTY, mine, shelf.items, self._cfg) for code, it in shelf.items.items()}
                rows += [_Row("popular", m, POPULAR_AR, self._popular(scored, mine, n)),
                         self._ready_row(scored, shelf, n)]
            return HomeOut(personalized=False, rows=await self._rows(rows, markets))

        everything = {code: it for shelf in markets.values() for code, it in shelf.items.items()}
        me = await self._customer(customer_id, everything)
        scored_in: dict[Market, dict[str, Scored]] = {}
        profiles: dict[Market, Profile] = {}
        for m, shelf in markets.items():
            profiles[m] = me.profile.within(frozenset(shelf.items), m)
            mine = self._shared_within(shared, shelf)
            scored_in[m] = {code: score(it, profiles[m], mine, shelf.items, self._cfg)
                            for code, it in shelf.items.items() if code not in me.profile.rejected}
        every_score = {code: s for scored in scored_in.values() for code, s in scored.items()}
        recent = [every_score[c] for c in me.recent if c in every_score][:n]
        recent = [Scored(code=s.code, score=s.score, reasons=("فتحتها قبل كده", *s.reasons[:1]), parts=s.parts)
                  for s in recent]

        rows = []
        for i, chosen in enumerate(plan(me.mix, list(markets), self._cfg.market_min_share)):
            m, shelf, scored = chosen.market, markets[chosen.market], scored_in[chosen.market]
            mine = self._shared_within(shared, shelf)
            rows.append(_Row("for_you", m, "مختارة ليك",
                             rank([s for c, s in scored.items() if c not in me.booked], shelf.items, n)))
            if i == 0:
                rows.append(_Row("continue", None, "كمّل من حيث وقفت", recent))
            if chosen.full:
                rows.append(_Row("similar", m, "شبه اللي عجبك",
                                 self._similar_to_liked(profiles[m], scored, shelf.items, n)))
                if m is not Market.RENT:                                   # a purchase budget: flats and plots
                    rows.append(_Row("budget", m, "على مقاس ميزانيتك",
                                     self._within_budget(profiles[m], scored, shelf.items, n)))
                rows.append(self._ready_row(scored, shelf, n))
            rows.append(_Row("popular", m, POPULAR_AR, self._popular(scored, mine, n)))
        return HomeOut(personalized=True, rows=await self._rows(rows, markets))

    async def order(self, customer_id: uuid.UUID, units: Sequence[UnitDetails],
                    market: Market = Market.SALE) -> tuple[list[UnitDetails], dict[str, str]]:
        """A units page's "الأنسب ليك": the same units, best first (a unit whose price may not be said last), and
        each one's strongest reason. A rejected unit stays (the filters asked for it) but goes to the end."""
        shelf = await self._market(market)
        me = await self._customer(customer_id, shelf.items)
        profile = me.profile.within(frozenset(shelf.items), market)
        mine = self._shared_within(await self.shared(), shelf)
        scored = {u.unit_code: score(shelf.items[u.unit_code], profile, mine, shelf.items, self._cfg)
                  for u in units if u.unit_code in shelf.items}
        ordered = sorted(units, key=lambda u: (u.unit_code in me.profile.rejected, u.price_egp is None,
                                               -(scored[u.unit_code].score if u.unit_code in scored else 0),
                                               u.unit_code))
        reasons = {code: s.reasons[0] for code, s in scored.items() if s.reasons and code not in me.profile.rejected}
        return ordered, reasons

    async def similar(self, unit_code: str, customer_id: uuid.UUID | None, limit: int = 8) -> SimilarOut:
        market = (await self._catalog.shelf_of(unit_code)).market
        shelf = await self._market(market)                                  # its market
        code = unit_code.strip().upper()
        target = shelf.items.get(code)
        if target is None:                                   # sold / reserved / unknown: like it, from its details
            found = await self._catalog.details_many([code])
            if not found:
                return SimilarOut(cards=[])
            target = (await self._items(market, found))[code]
        me = await self._customer(customer_id, shelf.items) if customer_id else None
        profile = me.profile.within(frozenset(shelf.items), market) if me else EMPTY
        mine = self._shared_within(await self.shared(), shelf)
        picks: list[Scored] = []
        for c, it in shelf.items.items():
            if c == code or (me and c in me.profile.rejected):
                continue
            close = similarity(it, target)
            fit = score(it, profile, mine, shelf.items, self._cfg).score / 100 if me else close
            picks.append(Scored(code=c, score=round(100 * (0.75 * close + 0.25 * fit)),
                                reasons=(_why_similar(it, target),), parts={"similar": close}))
        best = sorted(picks, key=lambda s: (-s.score, s.code))[:limit]
        return SimilarOut(cards=await self._cards_for(best, shelf.units))

    # ------------------------------------------------------------------------------------------------ the markets
    async def _market(self, market: Market) -> _Market:
        units = await self._catalog.browse(UnitSearch(), Shelf(market=market))
        return _Market(market=market, units=units, items=await self._items(market, units))

    async def _items(self, market: Market, units: Sequence[UnitDetails]) -> dict[str, Item]:
        """The units as the score sees them; a rental's furnishing and a plot's use and utilities from their cards'
        own facts (the same the pages show)."""
        if market is Market.SALE or not units:
            return {u.unit_code: Item.of(u, market) for u in units}
        where = await self._cards.where_of([u.unit_code for u in units])
        out = {}
        for u in units:
            w = where.get(u.unit_code)
            rent, land = (w.rent, w.land) if w else (None, None)
            out[u.unit_code] = Item.of(u, market, furnishing=rent.furnishing.value if rent else None,
                                       land_use=land.land_use.value if land else None,
                                       utilities=land.utilities.value if land else None)
        return out

    @staticmethod
    def _shared_within(shared: Shared, shelf: _Market) -> Shared:
        """Popularity among this market's units only (the most wanted plot = 1, however few look at plots)."""
        return Shared(popular=popularity({c: w for c, w in shared.popular.items() if c in shelf.items}),
                      cooccur=shared.cooccur)

    # ------------------------------------------------------------------------------------------------ rows
    def _popular(self, scored: dict[str, Scored], shared: Shared, n: int) -> list[Scored]:
        top = sorted((c for c in scored if shared.popular.get(c, 0) > 0), key=lambda c: (-shared.popular[c], c))[:n]
        return [Scored(code=c, score=scored[c].score, reasons=(POPULAR_AR,), parts=scored[c].parts)
                for c in top]

    def _ready_row(self, scored: dict[str, Scored], shelf: _Market, n: int) -> _Row:
        """For sale: "جاهزة للاستلام" (built). A rental or a plot: the soonest free, free now first ("متاحة دلوقتي",
        then "متاحة من 15 يناير") — the same order as "المتاحة الأول" on its page, so the row is never empty."""
        if shelf.market is Market.SALE:
            return _Row("ready", Market.SALE, "جاهزة للاستلام", self._ready(scored, shelf.items, n))
        today = self._clock.now_utc().date()
        priced = [s for c, s in scored.items() if shelf.items[c].price is not None]
        soonest = sorted(priced, key=lambda s: (max(shelf.items[s.code].delivery, today), -s.score, s.code))[:n]
        picks = []
        for s in soonest:
            free = shelf.items[s.code].delivery
            said = "متاحة دلوقتي" if free <= today else f"متاحة من {free.day} {MONTHS[free.month - 1]}"
            picks.append(Scored(code=s.code, score=s.score, reasons=(said, *s.reasons[:1]), parts=s.parts))
        return _Row("available", shelf.market, _AVAILABLE_AR[shelf.market], picks)

    def _ready(self, scored: dict[str, Scored], items: dict[str, Item], n: int) -> list[Scored]:
        ready = [s for c, s in scored.items() if items[c].ready and items[c].price is not None]
        return [Scored(code=s.code, score=s.score, reasons=("جاهزة للاستلام", *[r for r in s.reasons
                                                                              if r != "جاهزة للاستلام"][:1]),
                       parts=s.parts) for s in rank(ready, items, n)]

    def _similar_to_liked(self, profile: Profile, scored: dict[str, Scored], items: dict[str, Item],
                          n: int) -> list[Scored]:
        if not profile.liked:
            return []
        liked = {like.code for like in profile.liked}
        out = []
        for code, s in scored.items():
            if code in liked or "similar" not in s.parts or s.parts["similar"] < 0.55:
                continue
            near = most_similar_liked(items[code], profile.liked, items)
            reason = f"شبه {near[1].code} اللي {near[1].how_ar}" if near else None
            out.append(Scored(code=code, score=round(100 * s.parts["similar"]),
                              reasons=(reason, *s.reasons[:1]) if reason else s.reasons, parts=s.parts))
        return rank(out, items, n)

    def _within_budget(self, profile: Profile, scored: dict[str, Scored], items: dict[str, Item],
                       n: int) -> list[Scored]:
        raw = profile.stated.get(PreferenceField.BUDGET_TOTAL)
        if raw is None or not raw.isdigit():
            return []
        budget = int(raw)
        fits = [s for c, s in scored.items() if items[c].price is not None and (items[c].price or 0) <= budget]
        near = [s for s in fits if (items[s.code].price or 0) >= BUDGET_FLOOR * budget]    # not far below it
        fits = near if len(near) >= 2 else fits
        return [Scored(code=s.code, score=s.score, reasons=(under_budget(items[s.code], budget),), parts=s.parts)
                for s in rank(fits, items, n)]

    async def _rows(self, rows: list[_Row], markets: dict[Market, _Market]) -> list[HomeRow]:
        """Cards for every row; a unit in two rows at most; a row with fewer than two cards is left out."""
        units = [u for shelf in markets.values() for u in shelf.units]
        used: dict[str, int] = defaultdict(int)
        out = []
        for row in rows:
            kept = [p for p in row.picks if used[p.code] < 2]
            if len(kept) < 2:
                continue
            for p in kept:
                used[p.code] += 1
            out.append(HomeRow(key=row.key, kind=row.kind, market=row.market, title_ar=row.title,
                               cards=await self._cards_for(kept, units)))
        return out

    async def _cards_for(self, picks: Sequence[Scored], units: Sequence[UnitDetails]) -> list[RecommendedCard]:
        by_code = {u.unit_code: u for u in units}
        chosen = [by_code[p.code] for p in picks if p.code in by_code]
        cards = {c.code: c for c in await self._cards.cards_for(chosen)}
        return [RecommendedCard(card=cards[p.code], reason_ar=p.reasons[0] if p.reasons else None,
                                reasons_ar=list(p.reasons), score=p.score) for p in picks if p.code in cards]

    async def interest(self, customer_id: uuid.UUID) -> InterestOut:
        """Why the home page shows what it shows: the market mix, the plan and every note behind it."""
        available = [m for m in MARKETS if (await self._market(m)).items]
        me = await self._customer(customer_id, {})
        return InterestOut(shares=dict(me.mix.shares),
                           shown=[(r.market, r.full) for r in plan(me.mix, available, self._cfg.market_min_share)],
                           notes=sorted(me.notes, key=lambda n: n.at, reverse=True))

    # ------------------------------------------------------------------------------------------------ the customer
    async def profile(self, customer_id: uuid.UUID) -> Profile:
        """The customer's Profile (for test.py and phase 2): what the score sees."""
        units = await self._catalog.browse(UnitSearch())
        return (await self._customer(customer_id, {u.unit_code: Item.of(u) for u in units})).profile

    async def _customer(self, customer_id: uuid.UUID, items: dict[str, Item]) -> _Customer:
        now = self._clock.now_utc()
        since = now - timedelta(days=self._cfg.history_days)
        hl = self._cfg.half_life_days
        ctx = await self._catalog.buyer_context(customer_id)
        leads = select(Lead.id).where(Lead.customer_id == customer_id).scalar_subquery()
        async with self._db.session() as s:
            feedback = (await s.execute(select(Unit.code, LeadUnit.feedback, LeadUnit.reason, LeadUnit.updated_at)
                                        .select_from(LeadUnit).join(Unit, LeadUnit.unit_id == Unit.id)
                                        .where(LeadUnit.lead_id.in_(leads)))).all()
            favorites = (await s.execute(select(Unit.code, Favorite.created_at).select_from(Favorite)
                                         .join(Unit, Favorite.unit_id == Unit.id)
                                         .where(Favorite.customer_id == customer_id))).all()
            bookings = (await s.execute(select(Unit.code, Booking.status, Booking.created_at, ViewingSlot.starts_at)
                                        .select_from(Booking).join(Unit, Booking.unit_id == Unit.id)
                                        .join(ViewingSlot, Booking.slot_id == ViewingSlot.id)
                                        .where(Booking.lead_id.in_(leads), Booking.status.in_(_LIVE)))).all()
            events = (await s.execute(select(InteractionEvent.kind, Unit.code, InteractionEvent.value,
                                             InteractionEvent.context, InteractionEvent.occurred_at)
                                      .select_from(InteractionEvent)
                                      .outerjoin(Unit, InteractionEvent.unit_id == Unit.id)
                                      .where(InteractionEvent.customer_id == customer_id,
                                             InteractionEvent.occurred_at >= since)
                                      .order_by(InteractionEvent.occurred_at.desc()))).all()

        weights: dict[str, float] = defaultdict(float)
        touched: list[tuple[str, float, datetime, str]] = []    # (code, weight before fading, when, what): the mix
        searched: list[Touch] = []                              # the chat's searches: a market, no unit
        liked: dict[str, str] = {}
        opened: dict[str, int] = defaultdict(int)
        long_dwell: set[str] = set()
        filters: list[FilterUse] = []
        recent: list[str] = []
        for kind, code, value, context, at in events:
            fade = decay(age_days(at, now), hl)
            if kind is InteractionKind.FILTER and isinstance(context, dict):
                filters.append(_filter_use(context, FILTER_WEIGHT * fade))
                continue
            if kind is InteractionKind.SEARCH:
                market = context.get("market") if isinstance(context, dict) else None
                if isinstance(market, str) and market in Market._value2member_map_:
                    searched.append(Touch(Market(market), SEARCH_WEIGHT, at))
                continue
            if code is None:
                continue
            if kind is InteractionKind.DWELL:
                seconds = float(value or 0)
                w = DWELL_WEIGHT if seconds >= LONG_DWELL_S else SHORT_DWELL_WEIGHT
                weights[code] += w * fade
                touched.append((code, w, at, "dwell"))
                if seconds >= LONG_DWELL_S:
                    long_dwell.add(code)
            elif kind in KIND_WEIGHT and kind is not InteractionKind.FAVORITE:       # favorites: from the table
                weights[code] += KIND_WEIGHT[kind] * fade
                touched.append((code, KIND_WEIGHT[kind], at, kind.value))
            if kind in (InteractionKind.VIEW, InteractionKind.CLICK):
                opened[code] += 1
                if code not in recent:
                    recent.append(code)
        for code, at in favorites:
            weights[code] += KIND_WEIGHT[InteractionKind.FAVORITE] * decay(age_days(at, now), hl)
            touched.append((code, KIND_WEIGHT[InteractionKind.FAVORITE], at, "favorite"))
            liked.setdefault(code, "حفظتها")
        rejected: dict[str, FeedbackReason] = {}
        for code, fb, reason, at in feedback:
            if fb is UnitFeedback.LIKED:
                weights[code] += LIKED_WEIGHT * decay(age_days(at, now), hl)
                touched.append((code, LIKED_WEIGHT, at, "liked in chat"))
                liked.setdefault(code, "عجبتك")
            elif fb is UnitFeedback.REJECTED:
                rejected[code] = reason
            elif fb is UnitFeedback.SHOWN and at >= since:      # Daleel showed it: they asked for that market
                touched.append((code, SHOWN_WEIGHT, at, "shown in chat"))
        booked: set[str] = set()
        for code, status, at, starts in bookings:
            weights[code] += BOOKED_WEIGHT * decay(age_days(at, now), hl)
            touched.append((code, BOOKED_WEIGHT, at, "booked"))
            liked.setdefault(code, "حجزتها")
            if status is BookingStatus.BOOKED and starts > now:
                booked.add(code)
        for code in rejected:
            weights.pop(code, None)
            liked.pop(code, None)
        positives = (set(liked) | long_dwell | {c for c, n in opened.items() if n >= 2}) - set(rejected)
        profile = Profile(stated=dict(ctx.preferences), signals=tuple(_signals(weights)), filters=tuple(filters),
                          liked=tuple(Liked(c, how) for c, how in liked.items()), rejected=rejected,
                          positives=frozenset(positives))
        markets = await self._markets_of({code for code, _, _, _ in touched if code not in rejected})
        notes = [*(InterestNote(what=what, market=markets[code], weight=w, at=at, unit_code=code)
                   for code, w, at, what in touched if code in markets),
                 *(InterestNote(what="searched in chat", market=t.market, weight=t.weight, at=t.at) for t in searched)]
        interest = mix((Touch(n.market, n.weight, n.at) for n in notes), now, self._cfg.market_half_life_days)
        return _Customer(profile=profile, recent=[c for c in recent if c in items], booked=booked, mix=interest,
                         notes=notes)

    async def _markets_of(self, codes: set[str]) -> dict[str, Market]:
        """Each unit's market (sold ones too: what they looked at still says what they are after)."""
        if not codes:
            return {}
        async with self._db.session() as s:
            rows = (await s.execute(select(Unit.code, Project.market).select_from(Unit)
                                    .join(Building, Unit.building_id == Building.id)
                                    .join(Phase, Building.phase_id == Phase.id)
                                    .join(Project, Phase.project_id == Project.id)
                                    .where(Unit.code.in_(codes)))).all()
        return {str(code): Market(market) for code, market in rows}

    # ------------------------------------------------------------------------------------------------ everyone
    async def shared(self) -> Shared:
        """Popularity and co-occurrence over all customers (the synthetic ones too), reused for `cache_s` seconds."""
        if self._shared is not None and time.monotonic() - self._shared[0] < self._cfg.cache_s:
            return self._shared[1]
        now = self._clock.now_utc()
        hot_since = now - timedelta(days=self._cfg.popular_days)
        since = now - timedelta(days=self._cfg.history_days)
        async with self._db.session() as s:
            recent = (await s.execute(select(Unit.code, InteractionEvent.kind, func.count(),
                                             func.max(InteractionEvent.value))
                                      .select_from(InteractionEvent).join(Unit, InteractionEvent.unit_id == Unit.id)
                                      .where(InteractionEvent.occurred_at >= hot_since)
                                      .group_by(Unit.code, InteractionEvent.kind))).all()
            booked = (await s.execute(select(Unit.code, func.count()).select_from(Booking)
                                      .join(Unit, Booking.unit_id == Unit.id)
                                      .where(Booking.created_at >= hot_since, Booking.status.in_(_LIVE))
                                      .group_by(Unit.code))).all()
            wanted = (await s.execute(select(InteractionEvent.customer_id, Unit.code, InteractionEvent.kind,
                                             func.count(), func.max(InteractionEvent.value))
                                      .select_from(InteractionEvent).join(Unit, InteractionEvent.unit_id == Unit.id)
                                      .where(InteractionEvent.occurred_at >= since,
                                             InteractionEvent.kind.in_((InteractionKind.VIEW, InteractionKind.CLICK,
                                                                        InteractionKind.DWELL,
                                                                        InteractionKind.FAVORITE)))
                                      .group_by(InteractionEvent.customer_id, Unit.code, InteractionEvent.kind))).all()
            favorites = (await s.execute(select(Favorite.customer_id, Unit.code)
                                         .select_from(Favorite).join(Unit, Favorite.unit_id == Unit.id))).all()
        heat: dict[str, float] = defaultdict(float)
        for code, kind, count, top_value in recent:
            if kind is InteractionKind.DWELL:
                heat[code] += count if float(top_value or 0) >= LONG_DWELL_S else 0
            else:
                heat[code] += POPULAR_WEIGHT.get(kind, 0.0) * count
        for code, count in booked:
            heat[code] += POPULAR_BOOKING * count
        baskets: dict[uuid.UUID, set[str]] = defaultdict(set)
        for who, code, kind, count, top_value in wanted:
            long_dwell = kind is InteractionKind.DWELL and float(top_value or 0) >= LONG_DWELL_S
            opened_twice = kind in (InteractionKind.VIEW, InteractionKind.CLICK) and count >= 2
            if kind is InteractionKind.FAVORITE or long_dwell or opened_twice:
                baskets[who].add(code)
        for who, code in favorites:
            baskets[who].add(code)
        shared = Shared(popular=popularity(heat), cooccur=cooccurrence(frozenset(b) for b in baskets.values()))
        self._shared = (time.monotonic(), shared)
        return shared

    def forget_shared(self) -> None:
        """Tests and the simulator: the next call recomputes popularity and co-occurrence."""
        self._shared = None


def _signals(weights: dict[str, float]) -> list[Signal]:
    return [Signal(code, round(w, 4)) for code, w in weights.items() if w > 0]


def _filter_use(context: dict[str, object], weight: float) -> FilterUse:
    types = context.get("type")
    price_max = context.get("price_max")
    garden = context.get("garden")
    ready = context.get("ready")
    return FilterUse(weight=weight,
                     unit_types=tuple(str(t) for t in types) if isinstance(types, list) else (),
                     price_max=int(price_max) if isinstance(price_max, int | float) else None,
                     garden=garden if isinstance(garden, bool) else None,
                     ready=ready if isinstance(ready, bool) else None)


def _why_similar(item: Item, target: Item) -> str:
    """"أرخص بـ 300 ألف، بجنينة" — what sets this one apart from the unit on screen (the type is on the card).
    A rental: its monthly rent and furnishing; a plot: its price per m², use and size."""
    if item.market is Market.RENT:
        return _why_similar_rental(item, target)
    if item.market is Market.LAND:
        return _why_similar_plot(item, target)
    bits = []
    if item.price and target.price:
        gap = round(item.price - target.price, -5)
        if abs(gap) < 100_000:
            bits.append("بنفس السعر تقريبًا")
        elif abs(item.price / target.price - 1) <= 0.25:
            bits.append(f"{'أرخص' if gap < 0 else 'أغلى'} بـ {amount_ar(abs(gap))}")
    if item.garden and not target.garden:
        bits.append("بجنينة")
    elif item.view != target.view and item.view in ("pool", "garden"):
        bits.append("على حمام السباحة" if item.view == "pool" else "على الحديقة")
    elif item.area >= target.area * 1.1:
        bits.append(f"أوسع ({round(item.area)} م²)")
    if not bits:
        return "في نفس المرحلة" if item.phase == target.phase else f"نفس النوع: {item.type_ar}"
    return "، ".join(bits[:2])


def _why_similar_rental(item: Item, target: Item) -> str:
    """"أرخص بـ 1,500 جنيه في الشهر، مفروشة"."""
    bits = []
    if item.price and target.price:
        gap = round(item.price - target.price, -2)
        if abs(gap) < 0.03 * target.price:
            bits.append("بنفس الإيجار تقريبًا")
        elif abs(item.price / target.price - 1) <= 0.30:
            bits.append(f"{'أرخص' if gap < 0 else 'أغلى'} بـ {abs(gap):,} جنيه في الشهر")
    if item.furnishing and item.furnishing != target.furnishing:
        bits.append(FURNISHING_AR[Furnishing(item.furnishing)])
    elif item.area >= target.area * 1.1:
        bits.append(f"أوسع ({round(item.area)} م²)")
    return "، ".join(bits[:2]) or f"نفس النوع: {item.type_ar}"


def _why_similar_plot(item: Item, target: Item) -> str:
    """"المتر أرخص بـ 500 جنيه، تجاري"."""
    bits = []
    a, b = item.price_per_m2, target.price_per_m2
    if a and b:
        gap = round(a - b, -1)
        if abs(gap) < 0.03 * b:
            bits.append("بنفس سعر المتر تقريبًا")
        else:
            bits.append(f"المتر {'أرخص' if gap < 0 else 'أغلى'} بـ {abs(int(gap)):,} جنيه")
    if item.land_use and item.land_use != target.land_use:
        bits.append(LAND_USE_AR[LandUse(item.land_use)])
    elif abs(item.area - target.area) >= 0.1 * target.area:
        bits.append(f"{'أكبر' if item.area > target.area else 'أصغر'} ({round(item.area)} م²)")
    return "، ".join(bits[:2]) or "في نفس المشروع"
