"""PricingService — the ONLY place that decides whether a price may be said to a customer.

Rules (agreed with the team):
  * sold / reserved unit           → UNIT_UNAVAILABLE, no number
  * usable list = ACTIVE and its validity covers today (Cairo date); expired/rejected/draft are ignored
  * an approved ADDENDUM supersedes the base list
  * a pending/unverified list that is in force today and disagrees → CONFLICTING_SOURCES, no number
  * two usable lists of the same kind that disagree               → CONFLICTING_SOURCES, no number
  * nothing usable                                                → NO_SOURCE, no number
  * a live offer ("العروض") lowers a quotable price; `quote.offer` says by how much and until when
Money is whole EGP; every derived figure is computed with Decimal and rounded half-up once, at the end.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.core.clock import Clock
from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import Offer, OfferUnit, Unit
from daleel.db.session import Database
from daleel.domain.enums import (
    ApprovalStatus,
    InstallmentFrequency,
    Market,
    OfferStatus,
    PriceListKind,
    UnitStatus,
)
from daleel.domain.places import AGENT_MARKETS
from daleel.domain.pricing import (
    FeeBreakdown,
    FeeItem,
    OfferTerms,
    PaymentOptions,
    PlanOption,
    PriceQuote,
    PriceSource,
    QuoteStatus,
)
from daleel.repositories.catalog import UnitRepository
from daleel.repositories.pricing import ListedPrice, PricingRepository

_UNRESOLVED = frozenset({ApprovalStatus.UNVERIFIED, ApprovalStatus.PENDING_APPROVAL})
_PER_YEAR = {InstallmentFrequency.MONTHLY: 12, InstallmentFrequency.QUARTERLY: 4, InstallmentFrequency.NONE: 0}
_HUNDRED = Decimal(100)
# what Daleel hears when it asks for a quote, plans or fees of a listing that has none (the agent phase)
_NOT_FOR_SALE: dict[Market, str] = {
    Market.RENT: "{code} شقة للإيجار: إيجارها الشهري وتأمينها وأقل مدة للعقد في تفاصيلها، "
                 "ومالهاش خطط سداد ولا مصاريف تمليك.",
    Market.LAND: "{code} قطعة أرض: سعرها الإجمالي وسعر المتر في تفاصيلها، ومالهاش خطط سداد هنا.",
}


def _egp(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))




class PricingService:
    def __init__(self, db: Database, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    # ------------------------------------------------------------ public API
    async def quote(self, unit_code: str) -> PriceQuote:
        async with self._db.session() as s:
            unit = await self._unit(UnitRepository(s), unit_code)
            listed = await PricingRepository(s).prices_for_unit(unit.id)
            today = self._clock.today_local()
            return (await self._with_offers(s, {unit.id: self._decide(unit, listed, today)}, today))[unit.id]

    async def quotes_for(self, units: list[Unit]) -> dict[str, PriceQuote]:
        """Quotes for already-loaded units (one price query for all of them). Keyed by unit code."""
        today = self._clock.today_local()
        async with self._db.session() as s:
            listed = await PricingRepository(s).prices_for_units([u.id for u in units])
            quotes = await self._with_offers(s, {u.id: self._decide(u, listed.get(u.id, []), today) for u in units},
                                             today)
        return {u.code: quotes[u.id] for u in units}


    async def payment_options(self, unit_code: str) -> PaymentOptions:
        async with self._db.session() as s:
            unit = await self._unit(UnitRepository(s), unit_code)
            repo = PricingRepository(s)
            today = self._clock.today_local()
            quote = self._decide(unit, await repo.prices_for_unit(unit.id), today)
            quote = (await self._with_offers(s, {unit.id: quote}, today))[unit.id]
            if quote.price_egp is None:
                return PaymentOptions(quote=quote)
            rules = await repo.plans_for_phase(unit.building.phase_id)
        price = Decimal(quote.price_egp)
        plans = []
        for plan, rule in rules:
            net = price * (_HUNDRED - rule.discount_pct) / _HUNDRED
            down = net * plan.down_payment_pct / _HUNDRED
            count = plan.years * _PER_YEAR[plan.frequency]
            plans.append(PlanOption(
                plan_code=plan.code, name_ar=plan.name_ar, discount_pct=rule.discount_pct,
                net_price_egp=_egp(net), down_payment_pct=plan.down_payment_pct, down_payment_egp=_egp(down),
                years=plan.years, frequency=plan.frequency, installments_count=count,
                installment_egp=_egp((net - down) / count) if count else 0))
        return PaymentOptions(quote=quote, plans=tuple(plans))

    async def fees(self, unit_code: str) -> FeeBreakdown:
        async with self._db.session() as s:
            unit = await self._unit(UnitRepository(s), unit_code)
            repo = PricingRepository(s)
            today = self._clock.today_local()
            quote = self._decide(unit, await repo.prices_for_unit(unit.id), today)
            quote = (await self._with_offers(s, {unit.id: quote}, today))[unit.id]
            fees = await repo.fees_for_project(unit.building.phase.project_id)
        items = tuple(
            FeeItem(code=f.code, name_ar=f.name_ar, recurrence=f.recurrence, optional=f.optional,
                    percent=f.percent, note_ar=f.note_ar,
                    amount_egp=f.amount_egp if f.percent is None
                    else (_egp(Decimal(quote.price_egp) * f.percent / _HUNDRED) if quote.price_egp else None))
            for f in fees)
        return FeeBreakdown(quote=quote, fees=items)

    # ------------------------------------------------------------ offers
    @staticmethod
    async def _with_offers(s: AsyncSession, quotes: dict[uuid.UUID, PriceQuote],
                           today: date) -> dict[uuid.UUID, PriceQuote]:
        """A live offer lowers a quotable price (the payment plans and fees then follow the offer price)."""
        ok = [uid for uid, q in quotes.items() if q.status is QuoteStatus.OK and q.price_egp is not None]
        if not ok:
            return quotes
        offers = await live_offers(s, ok, today)
        out = dict(quotes)
        for uid, (offer, item) in offers.items():
            q = quotes[uid]
            assert q.price_egp is not None
            price, pct = offer_price(q.price_egp, offer.discount_pct, item.discount_pct, item.offer_price_egp)
            if price is None or price >= q.price_egp:
                continue                                       # an announcement, or nothing off: the price stands
            out[uid] = q.model_copy(update={"price_egp": price, "offer": OfferTerms(
                code=offer.code, discount_pct=pct, list_price_egp=q.price_egp, ends_on=offer.ends_on)})
        return out

    # ------------------------------------------------------------ rules
    @staticmethod
    async def _unit(repo: UnitRepository, code: str) -> Unit:
        unit = await repo.get_by_code(code)
        if unit is None:
            raise NotFound(f"مفيش وحدة بالكود {code.strip().upper()} في المشروع.", unit_code=code)
        market = unit.building.phase.project.market
        if market not in AGENT_MARKETS:          # a quote, plans and fees are for flats to buy only
            raise ValidationFailed(_NOT_FOR_SALE[market].format(code=unit.code), unit_code=unit.code,
                                   market=market.value)
        return unit

    @staticmethod
    def decide(unit: Unit, listed: list[ListedPrice], today: date) -> PriceQuote:
        """The one rule for which price may be quoted today (also used by the price desk inside its transaction)."""
        return PricingService._decide(unit, listed, today)

    @staticmethod
    def _decide(unit: Unit, listed: list[ListedPrice], today: date) -> PriceQuote:
        def result(status: QuoteStatus, chosen: ListedPrice | None = None) -> PriceQuote:
            return PriceQuote(
                unit_code=unit.code, status=status, unit_status=unit.status,
                price_egp=chosen.price_egp if chosen else None,
                source=PriceSource(price_list_version=chosen.price_list.version,
                                   title_ar=chosen.price_list.title_ar,
                                   valid_until=chosen.ends) if chosen else None)

        if unit.status is not UnitStatus.AVAILABLE:
            return result(QuoteStatus.UNIT_UNAVAILABLE)

        live = [lp for lp in listed if lp.in_force(today)]
        usable = [lp for lp in live if lp.price_list.status is ApprovalStatus.ACTIVE]
        if not usable:
            return result(QuoteStatus.NO_SOURCE)

        addenda = [lp for lp in usable if lp.price_list.kind is PriceListKind.ADDENDUM]
        tier = addenda or usable                                   # an approved addendum overrides the base
        if len({lp.price_egp for lp in tier}) > 1:
            return result(QuoteStatus.CONFLICTING_SOURCES)
        chosen = tier[-1]

        if any(lp.price_list.status in _UNRESOLVED and lp.price_egp != chosen.price_egp for lp in live):
            return result(QuoteStatus.CONFLICTING_SOURCES)
        return result(QuoteStatus.OK, chosen)


def offer_price(price: int, offer_pct: Decimal | None, unit_pct: Decimal | None,
                unit_price: int | None) -> tuple[int | None, Decimal]:
    """The price under an offer: the unit's own set price, else its own percentage, else the offer's (to the
    nearest 1,000 EGP). Returns (price or None when nothing is off, the percentage off)."""
    if unit_price is not None:
        return unit_price, (Decimal(price - unit_price) * _HUNDRED / Decimal(price)).quantize(Decimal("0.1"))
    pct = unit_pct if unit_pct is not None else offer_pct
    if not pct:
        return None, Decimal(0)
    off = Decimal(price) * (_HUNDRED - pct) / _HUNDRED
    return int((off / 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP)) * 1000, pct


async def live_offers(s: AsyncSession, unit_ids: list[uuid.UUID],
                      today: date) -> dict[uuid.UUID, tuple[Offer, OfferUnit]]:
    """The live offer of each unit today (at most one per unit: the newest wins should two ever overlap)."""
    rows = (await s.execute(
        select(Offer, OfferUnit).join(OfferUnit, OfferUnit.offer_id == Offer.id)
        .where(OfferUnit.unit_id.in_(unit_ids), OfferUnit.removed_at.is_(None), Offer.status == OfferStatus.LIVE,
               Offer.starts_on <= today, or_(Offer.ends_on.is_(None), Offer.ends_on >= today))
        .order_by(Offer.created_at))).all()
    return {item.unit_id: (offer, item) for offer, item in rows}
