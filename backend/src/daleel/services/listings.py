"""ListingService — Daleel's flats for rent and plots of land (the agent phase), next to CatalogService's flats for
sale, which it never changes.

A search is shaped by the CRM exactly like a sale search (CatalogService.scope_for / buyer_context): the customer's
stated project when it is in this market, else their stated governorate; rejected units are never re-offered;
shown ones come back marked; at most PER_PROJECT per project and MAX_CARDS in total; nothing within the budget →
the nearest listings at most ALTERNATIVE_BUDGET_STRETCH above it. Prices are PricingService's decision (the monthly
rent of a flat, the total of a plot).

`details` and `compare` take a unit of ANY market and say which project it is in; `compare` refuses to mix markets.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import Unit
from daleel.db.session import Database
from daleel.domain.catalog import ALTERNATIVE_BUDGET_STRETCH, MAX_CARDS, PER_PROJECT, UnitDetails, UnitSearch
from daleel.domain.enums import Market
from daleel.domain.listings import (
    Comparison,
    LandDetails,
    LandGroup,
    LandListing,
    LandResult,
    LandSearch,
    ListingPlace,
    ListingSort,
    RentalDetails,
    RentalGroup,
    RentalListing,
    RentalResult,
    RentSearch,
)
from daleel.domain.places import FURNISHING_AR, GOVERNORATE_AR, LAND_USE_AR, PAPERS_AR, UTILITIES_AR
from daleel.domain.pricing import PriceQuote
from daleel.repositories.catalog import UnitRepository
from daleel.services.catalog import ANONYMOUS, MAX_COMPARE, BuyerContext, CatalogService, SearchScope, unit_details
from daleel.services.pricing import PricingService

Listing = RentalListing | LandListing
AnyDetails = UnitDetails | RentalDetails | LandDetails


def place_of(unit: Unit) -> ListingPlace:
    """Input: a unit loaded with building → phase → project."""
    p = unit.building.phase.project
    return ListingPlace(project_code=p.code, project_name_ar=p.name_ar,
                        place_ar=f"{p.city_ar}، {GOVERNORATE_AR[p.governorate]}")


def rental_fields(unit: Unit, quote: PriceQuote) -> dict[str, Any]:
    terms = unit.rental
    if terms is None:                                   # a rent project's flat always has its terms (R1)
        raise NotFound(f"شروط إيجار {unit.code} مش متسجلة.", unit_code=unit.code)
    return {
        "unit_code": unit.code, "unit_type": unit.unit_type_code, "unit_type_ar": unit.unit_type.name_ar,
        "bedrooms": unit.unit_type.bedrooms, "bathrooms": unit.baths, "floor": unit.floor, "area_m2": unit.area_m2,
        "view": unit.view, "finishing": unit.finishing, "furnishing": terms.furnishing,
        "furnishing_ar": FURNISHING_AR[terms.furnishing], "price_status": quote.status,
        "monthly_rent_egp": quote.price_egp, "deposit_egp": terms.deposit_egp, "min_months": terms.min_months,
        "available_from": unit.delivery_date,
    }


def land_fields(unit: Unit, quote: PriceQuote) -> dict[str, Any]:
    plot = unit.land
    if plot is None:                                    # a land project's plot always has its facts (L1)
        raise NotFound(f"بيانات القطعة {unit.code} مش متسجلة.", unit_code=unit.code)
    price = quote.price_egp
    return {
        "unit_code": unit.code, "area_m2": unit.area_m2, "land_use": plot.land_use,
        "land_use_ar": LAND_USE_AR[plot.land_use], "build_ratio_pct": plot.build_ratio_pct,
        "floors_above_ground": plot.floors_above_ground, "frontage_m": plot.frontage_m,
        "street_width_m": plot.street_width_m, "facades": plot.facades, "utilities": plot.utilities,
        "utilities_ar": UTILITIES_AR[plot.utilities], "papers": plot.papers, "papers_ar": PAPERS_AR[plot.papers],
        "price_status": quote.status, "price_egp": price,
        "price_per_m2_egp": round(price / unit.area_m2) if price is not None and unit.area_m2 else None,
        "available_from": unit.delivery_date,
    }


@dataclass(frozen=True, slots=True)
class _Hit:
    unit: Unit
    quote: PriceQuote

    @property
    def price(self) -> int:
        return self.quote.price_egp or 0


# ties are always broken by unit code → the same search returns the same order every time
_SORT: dict[ListingSort, Callable[[_Hit], Any]] = {
    ListingSort.BEST_MATCH: lambda h: (h.price, h.unit.code),
    ListingSort.PRICE_ASC: lambda h: (h.price, h.unit.code),
    ListingSort.PRICE_DESC: lambda h: (-h.price, h.unit.code),
    ListingSort.AREA_DESC: lambda h: (-h.unit.area_m2, h.unit.code),
    ListingSort.AVAILABLE_ASC: lambda h: (h.unit.delivery_date, h.unit.code),
}


@dataclass(frozen=True, slots=True)
class _Picked:
    hits: list[_Hit]
    rejected: int
    unpriced: int


def _pick(units: Sequence[Unit], quotes: Mapping[str, PriceQuote], ctx: BuyerContext, *, low: int | None,
          high: int | None, needs_price: bool, sort: ListingSort) -> _Picked:
    hits: list[_Hit] = []
    rejected = unpriced = 0
    for unit in units:
        quote = quotes[unit.code]
        price = quote.price_egp
        if price is None:
            if needs_price:
                unpriced += 1
                continue
        elif (high is not None and price > high) or (low is not None and price < low):
            continue
        if unit.code in ctx.rejected:
            rejected += 1
            continue
        hits.append(_Hit(unit, quote))
    if sort is ListingSort.BEST_MATCH and high is not None:
        hits.sort(key=lambda h: (high - h.price, h.unit.code))        # "في حدود 10 آلاف" = close to 10, not cheapest
    else:
        hits.sort(key=lambda h: (h.quote.price_egp is None, _SORT[sort](h)))    # an unpriced one goes last
    return _Picked(hits, rejected, unpriced)


def _groups(hits: list[_Hit], per_project: int, max_cards: int,
            build: Callable[[_Hit], Listing]) -> tuple[list[tuple[ListingPlace, int, list[Listing]]], list[str]]:
    """Best project first (by its best listing), ≤ per_project each, ≤ max_cards overall."""
    by_project: dict[str, list[_Hit]] = {}
    for hit in hits:
        by_project.setdefault(hit.unit.building.phase.project.code, []).append(hit)
    out: list[tuple[ListingPlace, int, list[Listing]]] = []
    not_shown: list[str] = []
    cards = 0
    for code, project_hits in by_project.items():
        room = min(per_project, max_cards - cards)
        if room <= 0:
            not_shown.append(code)
            continue
        top = project_hits[:room]
        cards += len(top)
        out.append((place_of(top[0].unit), len(project_hits), [build(h) for h in top]))
    return out, not_shown


class ListingService:
    def __init__(self, db: Database, pricing: PricingService, catalog: CatalogService) -> None:
        self._db, self._pricing, self._catalog = db, pricing, catalog

    # ------------------------------------------------------------------ search
    async def search_rentals(self, q: RentSearch, customer_id: uuid.UUID | None = None, *,
                             per_project: int = PER_PROJECT, max_cards: int = MAX_CARDS) -> RentalResult:
        ctx, scope, units, quotes = await self._load(
            Market.RENT, customer_id,
            UnitSearch(unit_types=q.unit_types, delivery_by=q.available_by, area_min_m2=q.area_min_m2,
                       exclude_codes=q.exclude_codes))
        units = [u for u in units if u.rental is not None
                 and (not q.furnishings or u.rental.furnishing in q.furnishings)
                 and (q.months_max is None or u.rental.min_months <= q.months_max)
                 and (q.deposit_max_egp is None or u.rental.deposit_egp <= q.deposit_max_egp)]

        def build(h: _Hit) -> Listing:
            return RentalListing.model_validate(rental_fields(h.unit, h.quote)
                                                | {"previously_shown": h.unit.code in ctx.shown})

        picked = _pick(units, quotes, ctx, low=q.rent_min_egp, high=q.rent_max_egp, needs_price=q.needs_price,
                       sort=q.sort_by)
        groups, not_shown = _groups(picked.hits, per_project, max_cards, build)
        alternatives: list[tuple[ListingPlace, int, list[Listing]]] = []
        if not picked.hits and q.rent_max_egp is not None:
            near = _pick(units, quotes, ctx, low=None, high=int(q.rent_max_egp * (1 + ALTERNATIVE_BUDGET_STRETCH)),
                         needs_price=True, sort=ListingSort.PRICE_ASC)
            alternatives, _ = _groups(near.hits, per_project, per_project, build)
        return RentalResult(
            **self._head(scope, picked, not_shown),
            groups=tuple(RentalGroup(**place.model_dump(), total_matches=n, units=tuple(u))
                         for place, n, u in groups),
            alternatives=tuple(RentalGroup(**place.model_dump(), total_matches=n, units=tuple(u))
                               for place, n, u in alternatives))

    async def search_lands(self, q: LandSearch, customer_id: uuid.UUID | None = None, *,
                           per_project: int = PER_PROJECT, max_cards: int = MAX_CARDS) -> LandResult:
        ctx, scope, units, quotes = await self._load(
            Market.LAND, customer_id,
            UnitSearch(area_min_m2=q.area_min_m2, area_max_m2=q.area_max_m2, exclude_codes=q.exclude_codes),
            land=q)
        units = [u for u in units if u.land is not None]

        def build(h: _Hit) -> Listing:
            return LandListing.model_validate(land_fields(h.unit, h.quote)
                                              | {"previously_shown": h.unit.code in ctx.shown})

        picked = _pick(units, quotes, ctx, low=q.budget_min_egp, high=q.budget_max_egp, needs_price=q.needs_price,
                       sort=q.sort_by)
        groups, not_shown = _groups(picked.hits, per_project, max_cards, build)
        alternatives: list[tuple[ListingPlace, int, list[Listing]]] = []
        if not picked.hits and q.budget_max_egp is not None:
            near = _pick(units, quotes, ctx, low=None, high=int(q.budget_max_egp * (1 + ALTERNATIVE_BUDGET_STRETCH)),
                         needs_price=True, sort=ListingSort.PRICE_ASC)
            alternatives, _ = _groups(near.hits, per_project, per_project, build)
        return LandResult(
            **self._head(scope, picked, not_shown),
            groups=tuple(LandGroup(**place.model_dump(), total_matches=n, units=tuple(u))
                         for place, n, u in groups),
            alternatives=tuple(LandGroup(**place.model_dump(), total_matches=n, units=tuple(u))
                               for place, n, u in alternatives))

    async def _load(self, market: Market, customer_id: uuid.UUID | None, q: UnitSearch,
                    land: LandSearch | None = None
                    ) -> tuple[BuyerContext, SearchScope, list[Unit], dict[str, PriceQuote]]:
        ctx = await self._catalog.buyer_context(customer_id) if customer_id is not None else ANONYMOUS
        scope = await self._catalog.scope_for(ctx, market)
        async with self._db.session() as s:
            units = await UnitRepository(s).search_available(
                q, project_codes=scope.projects, market=market, governorates=scope.governorates,
                land_uses=land.land_uses if land else (), utilities=land.utilities if land else None)
        return ctx, scope, units, await self._pricing.quotes_for(units)

    @staticmethod
    def _head(scope: SearchScope, picked: _Picked, not_shown: list[str]) -> dict[str, Any]:
        return {"project_scope": scope.project,
                "governorate_scope": GOVERNORATE_AR[scope.governorate] if scope.governorate else None,
                "total_matches": len(picked.hits), "projects_not_shown": tuple(not_shown),
                "excluded_rejected": picked.rejected, "excluded_unpriced": picked.unpriced}

    # ------------------------------------------------------------------ one unit, side by side
    async def details(self, unit_code: str) -> AnyDetails:
        """A listed unit of any market: a flat to buy (as CatalogService describes it), a flat for rent with its
        terms, or a plot with its facts — the last two saying which project they are in."""
        async with self._db.session() as s:
            unit = await UnitRepository(s).get_by_code(unit_code)
        if unit is None:
            raise NotFound(f"مفيش وحدة بالكود {unit_code.strip().upper()}.", unit_code=unit_code)
        quote = (await self._pricing.quotes_for([unit]))[unit.code]
        return self._details(unit, quote)

    async def compare(self, unit_codes: list[str]) -> Comparison:
        codes = list(dict.fromkeys(c.strip().upper() for c in unit_codes))      # de-duplicate, keep order
        if not 2 <= len(codes) <= MAX_COMPARE:
            raise ValidationFailed(f"المقارنة بتكون بين 2 و{MAX_COMPARE} وحدات.", count=len(codes))
        async with self._db.session() as s:
            units = {u.code: u for u in await UnitRepository(s).get_many(codes)}
        missing = [c for c in codes if c not in units]
        if missing:
            raise NotFound(f"مش لاقي الوحدات دي: {', '.join(missing)}", missing=missing)
        markets = {units[c].building.phase.project.market for c in codes}
        if len(markets) > 1:
            raise ValidationFailed("مينفعش أقارن شقة تمليك بشقة إيجار أو بقطعة أرض: المقارنة بين وحدات من نفس "
                                   "النوع بس.", markets=sorted(m.value for m in markets))
        quotes = await self._pricing.quotes_for(list(units.values()))
        found = [self._details(units[c], quotes[c]) for c in codes]
        market = markets.pop()
        return Comparison(market=market,
                          sale=tuple(d for d in found if isinstance(d, UnitDetails)),
                          rentals=tuple(d for d in found if isinstance(d, RentalDetails)),
                          lands=tuple(d for d in found if isinstance(d, LandDetails)))

    @staticmethod
    def _details(unit: Unit, quote: PriceQuote) -> AnyDetails:
        market = unit.building.phase.project.market
        if market is Market.SALE:
            return unit_details(unit, quote)
        extra = place_of(unit).model_dump() | {
            "status": unit.status,
            "price_list_version": quote.source.price_list_version if quote.source else None}
        if market is Market.RENT:
            return RentalDetails.model_validate(rental_fields(unit, quote) | extra)
        return LandDetails.model_validate(land_fields(unit, quote) | extra)
