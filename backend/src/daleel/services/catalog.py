"""CatalogService — finding and describing units. Prices always come from PricingService's decision.

A search for a customer is shaped by what the CRM knows, never by what the model sends:
  * project scope: a project the customer STATED → only that project (the model can't wander off) — when it is in
    the market being searched (a rent project says nothing about flats to buy);
  * governorate scope: no project scope, but a governorate the customer STATED → only projects there;
  * rejected units are never re-offered; units shown before come back marked `previously_shown`;
  * "best" = most saved preferences satisfied (beyond the filters sent), then cheapest — computed here, so the same
    search always gives the same order;
  * at most PER_PROJECT units per project and MAX_CARDS in total; nothing within budget → the nearest units at most
    ALTERNATIVE_BUDGET_STRETCH above it, with exactly how much more they cost.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import select

from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import Project, Unit
from daleel.db.session import Database
from daleel.domain.catalog import (
    ALTERNATIVE_BUDGET_STRETCH,
    FLOOR_BANDS,
    MAX_CARDS,
    PER_PROJECT,
    AlternativeUnit,
    ProjectGroup,
    SearchResult,
    SortBy,
    UnitDetails,
    UnitMatch,
    UnitSearch,
)
from daleel.domain.crm import FloorPref
from daleel.domain.enums import (
    ConstructionStatus,
    Furnishing,
    Governorate,
    LandUse,
    Market,
    PreferenceField,
    PreferenceStatus,
    UnitFeedback,
    Utilities,
)
from daleel.domain.places import AGENT_MARKETS, GOVERNORATE_AR
from daleel.domain.pricing import PriceQuote
from daleel.repositories.catalog import UnitRepository
from daleel.repositories.crm import CrmRepository
from daleel.services.leads import ProjectDirectory, ensure_lead
from daleel.services.pricing import PricingService

MAX_COMPARE = 4

_KNOWN = (PreferenceStatus.STATED, PreferenceStatus.INFERRED)     # preferences solid enough to rank by


@dataclass(frozen=True, slots=True)
class BuyerContext:
    """What the CRM knows that shapes ONE customer's search (input to `search`; never sent by the model)."""
    project_scope: str | None = None                              # a project the customer STATED, else all
    governorate: Governorate | None = None                        # a governorate the customer STATED, else all
    preferences: Mapping[PreferenceField, str] = field(default_factory=dict)   # stated / inferred values
    rejected: frozenset[str] = frozenset()                        # unit codes the customer rejected
    shown: frozenset[str] = frozenset()                           # unit codes shown and not rejected


ANONYMOUS = BuyerContext()                                        # e.g. a staff search: no personalisation


@dataclass(frozen=True, slots=True)
class SearchScope:
    """Where ONE search may look, decided from the CRM for the market searched: one project, or one governorate,
    or everywhere. Never both: a project already says where it is."""
    project: str | None = None
    governorate: Governorate | None = None

    @property
    def projects(self) -> tuple[str, ...]:
        return (self.project,) if self.project else ()

    @property
    def governorates(self) -> tuple[Governorate, ...]:
        return (self.governorate,) if self.governorate else ()


EVERYWHERE = SearchScope()


@dataclass(frozen=True, slots=True)
class Shelf:
    """Which listings the website's pages show (batch R1): ONE market (flats for sale or for rent never share a
    page), optionally some governorates and projects, and a rental's furnishing. Never sent by the model."""
    market: Market = Market.SALE
    governorates: tuple[Governorate, ...] = ()
    projects: tuple[str, ...] = ()                                # project codes
    furnishing: Furnishing | None = None
    land_uses: tuple[LandUse, ...] = ()                         # a plot's (batch L1)
    utilities: Utilities | None = None


FOR_SALE = Shelf()


@dataclass(frozen=True, slots=True)
class _Hit:
    unit: Unit
    quote: PriceQuote
    matched: tuple[PreferenceField, ...]

    @property
    def price(self) -> int | None:
        return self.quote.price_egp


# ties are always broken by unit code → the same search returns the same order every time
_SORT_KEYS: dict[SortBy, Callable[[_Hit], Any]] = {
    SortBy.BEST_MATCH: lambda h: (-len(h.matched), h.price or 0, h.unit.code),
    SortBy.PRICE_ASC: lambda h: (h.price or 0, h.unit.code),
    SortBy.PRICE_DESC: lambda h: (-(h.price or 0), h.unit.code),
    SortBy.AREA_DESC: lambda h: (-h.unit.area_m2, h.unit.code),
    SortBy.DELIVERY_ASC: lambda h: (h.unit.delivery_date, h.unit.code),
}

# the website's units page: the same orders, on full unit details; a unit whose price may not be said goes last
_BROWSE_KEYS: dict[SortBy, Callable[[UnitDetails], Any]] = {
    SortBy.BEST_MATCH: lambda u: (u.price_egp is None, u.price_egp or 0, u.unit_code),
    SortBy.PRICE_ASC: lambda u: (u.price_egp is None, u.price_egp or 0, u.unit_code),
    SortBy.PRICE_DESC: lambda u: (u.price_egp is None, -(u.price_egp or 0), u.unit_code),
    SortBy.AREA_DESC: lambda u: (-u.area_m2, u.price_egp is None, u.price_egp or 0, u.unit_code),
    SortBy.DELIVERY_ASC: lambda u: (u.delivery_date, u.price_egp is None, u.price_egp or 0, u.unit_code),
}


def _in_band(floor: int, pref: FloorPref) -> bool:
    low, high = FLOOR_BANDS[pref]
    return floor >= low and (high is None or floor <= high)


def _soft_matches(unit: Unit, price: int | None, prefs: Mapping[PreferenceField, str],
                  q: UnitSearch) -> tuple[PreferenceField, ...]:
    """Saved preferences this unit satisfies — only those NOT already sent as a filter (those hold for every hit)."""
    phase = unit.building.phase
    checks: dict[PreferenceField, tuple[bool, Callable[[str], bool]]] = {
        PreferenceField.UNIT_TYPE: (not q.unit_types, lambda v: unit.unit_type_code == v),
        PreferenceField.BUDGET_TOTAL: (q.budget_max_egp is None, lambda v: price is not None and price <= int(v)),
        PreferenceField.READY_NOW: (q.ready_now is None,
                                    lambda v: v == "true" and phase.construction_status is ConstructionStatus.READY),
        PreferenceField.DELIVERY_BY: (q.delivery_by is None, lambda v: unit.delivery_date <= date.fromisoformat(v)),
        PreferenceField.PHASE: (not q.phases, lambda v: phase.code == v),
        PreferenceField.VIEW: (not q.views, lambda v: unit.view == v),
        PreferenceField.FLOOR_PREF: (q.floor_min is None and q.floor_max is None,
                                     lambda v: _in_band(unit.floor, FloorPref(v))),
        PreferenceField.GARDEN_REQUIRED: (q.garden_required is None, lambda v: (unit.garden_m2 > 0) == (v == "true")),
        PreferenceField.AREA_MIN: (q.area_min_m2 is None, lambda v: unit.area_m2 >= int(v)),
    }
    return tuple(f for f, (applies, test) in checks.items()
                 if applies and (value := prefs.get(f)) is not None and test(value))


def _summary_fields(unit: Unit, quote: PriceQuote) -> dict[str, object]:
    phase = unit.building.phase
    return {
        "unit_code": unit.code, "unit_type": unit.unit_type_code, "unit_type_ar": unit.unit_type.name_ar,
        "bedrooms": unit.unit_type.bedrooms, "phase_code": phase.code, "phase_name_ar": phase.name_ar,
        "construction_status": phase.construction_status, "building": unit.building.code, "floor": unit.floor,
        "area_m2": unit.area_m2, "garden_m2": unit.garden_m2, "view": unit.view, "finishing": unit.finishing,
        "delivery_date": unit.delivery_date, "price_status": quote.status, "price_egp": quote.price_egp,
        "list_price_egp": quote.offer.list_price_egp if quote.offer else None,
        "offer_pct": quote.offer.discount_pct if quote.offer else None,
        "offer_ends_on": quote.offer.ends_on if quote.offer else None,
    }


def _match_fields(hit: _Hit, ctx: BuyerContext) -> dict[str, object]:
    return _summary_fields(hit.unit, hit.quote) | {"matched": hit.matched,
                                                    "previously_shown": hit.unit.code in ctx.shown}


def unit_details(unit: Unit, quote: PriceQuote) -> UnitDetails:
    """A loaded unit (building → phase → project, type) + its price decision → the details everyone shows."""
    return UnitDetails.model_validate(_summary_fields(unit, quote) | {
        "status": unit.status, "bathrooms": unit.baths,
        "construction_pct": unit.building.phase.construction_pct,
        "price_list_version": quote.source.price_list_version if quote.source else None,
    })


class CatalogService:
    def __init__(self, db: Database, pricing: PricingService, projects: ProjectDirectory) -> None:
        self._db = db
        self._pricing = pricing
        self._projects = projects

    async def buyer_context(self, customer_id: uuid.UUID) -> BuyerContext:
        """The customer's project scope, saved preferences and unit history, fresh from the CRM."""
        lead_id = await ensure_lead(self._db, customer_id, await self._projects.project_id())
        async with self._db.session() as s:
            repo = CrmRepository(s)
            prefs = await repo.preferences(lead_id)
            history = await repo.unit_feedback(lead_id)
        project = prefs.get(PreferenceField.PROJECT.value)
        place = prefs.get(PreferenceField.GOVERNORATE.value)
        return BuyerContext(
            project_scope=project.value if project and project.status is PreferenceStatus.STATED else None,
            governorate=Governorate(place.value) if place is not None and place.status is PreferenceStatus.STATED
            and place.value is not None and place.value in Governorate else None,
            preferences={p.field: p.value for p in prefs.values() if p.status in _KNOWN and p.value is not None},
            rejected=frozenset(h.unit.code for h in history if h.feedback is UnitFeedback.REJECTED),
            shown=frozenset(h.unit.code for h in history if h.feedback is not UnitFeedback.REJECTED),
        )

    async def search(self, q: UnitSearch, customer_id: uuid.UUID | None = None, *,
                     per_project: int = PER_PROJECT, max_cards: int = MAX_CARDS) -> SearchResult:
        """Available units for `q`, grouped by project. With `customer_id`, shaped by that customer's CRM record."""
        ctx = await self.buyer_context(customer_id) if customer_id is not None else ANONYMOUS
        scope = await self.scope_for(ctx, Market.SALE)
        async with self._db.session() as s:
            units = await UnitRepository(s).search_available(q, project_codes=scope.projects,
                                                             governorates=scope.governorates)
        quotes = await self._pricing.quotes_for(units)

        hits, rejected, unpriced = self._match(units, quotes, q, ctx, q.budget_max_egp)
        groups, not_shown = self._group(hits, ctx, per_project, max_cards)
        alternatives: tuple[AlternativeUnit, ...] = ()
        if not hits and q.budget_max_egp is not None:
            budget = q.budget_max_egp
            stretched = int(budget * (1 + ALTERNATIVE_BUDGET_STRETCH))
            near, _, _ = self._match(units, quotes, q.model_copy(update={"sort_by": SortBy.PRICE_ASC}), ctx, stretched)
            alternatives = tuple(
                AlternativeUnit.model_validate(_match_fields(h, ctx) | {"over_budget_egp": (h.price or 0) - budget})
                for h in near[:per_project])
        return SearchResult(project_scope=scope.project,
                            governorate_scope=GOVERNORATE_AR[scope.governorate] if scope.governorate else None,
                            total_matches=len(hits), groups=groups,
                            projects_not_shown=not_shown, excluded_rejected=rejected, excluded_unpriced=unpriced,
                            alternatives=alternatives)

    async def scope_for(self, ctx: BuyerContext, market: Market) -> SearchScope:
        """The customer's stated project, when it is in `market` (an unknown or other-market project doesn't
        narrow this search); otherwise their stated governorate; otherwise everywhere."""
        if ctx.project_scope:
            async with self._db.session() as s:
                in_market = await s.scalar(select(Project.market).where(Project.code == ctx.project_scope))
            if in_market is market:
                return SearchScope(project=ctx.project_scope)
        return SearchScope(governorate=ctx.governorate) if ctx.governorate else EVERYWHERE

    @staticmethod
    def _match(units: list[Unit], quotes: Mapping[str, PriceQuote], q: UnitSearch, ctx: BuyerContext,
               budget_max: int | None) -> tuple[list[_Hit], int, int]:
        """(hits sorted best first, rejected-but-matching count, unpriced-but-matching count)."""
        hits: list[_Hit] = []
        rejected = unpriced = 0
        for unit in units:
            quote = quotes[unit.code]
            price = quote.price_egp
            if price is None:
                if q.needs_price:            # budget can't be verified / can't be ranked by price → don't guess
                    unpriced += 1
                    continue
            elif (budget_max and price > budget_max) or (q.budget_min_egp and price < q.budget_min_egp):
                continue
            if unit.code in ctx.rejected:
                rejected += 1
                continue
            hits.append(_Hit(unit, quote, _soft_matches(unit, price, ctx.preferences, q)))
        if q.sort_by is SortBy.BEST_MATCH and budget_max:
            # "في حدود 7 مليون" means close to 7: equal matches go closest to the budget first, not cheapest
            hits.sort(key=lambda h: (-len(h.matched), budget_max - (h.price or 0), h.unit.code))
        else:
            hits.sort(key=_SORT_KEYS[q.sort_by])
        return hits, rejected, unpriced

    @staticmethod
    def _group(hits: list[_Hit], ctx: BuyerContext, per_project: int,
               max_cards: int) -> tuple[tuple[ProjectGroup, ...], tuple[str, ...]]:
        """Best project first (by its best unit), ≤ per_project each, ≤ max_cards overall."""
        by_project: dict[str, list[_Hit]] = {}
        for hit in hits:                                      # hits are sorted → first seen = best project
            by_project.setdefault(hit.unit.building.phase.project.code, []).append(hit)
        groups: list[ProjectGroup] = []
        not_shown: list[str] = []
        cards = 0
        for code, project_hits in by_project.items():
            room = min(per_project, max_cards - cards)
            if room <= 0:
                not_shown.append(code)
                continue
            top = project_hits[:room]
            cards += len(top)
            groups.append(ProjectGroup(
                project_code=code, project_name_ar=top[0].unit.building.phase.project.name_ar,
                total_matches=len(project_hits),
                units=tuple(UnitMatch.model_validate(_match_fields(h, ctx)) for h in top)))
        return tuple(groups), tuple(not_shown)

    async def browse(self, q: UnitSearch, shelf: Shelf = FOR_SALE) -> list[UnitDetails]:
        """Every AVAILABLE unit on `shelf` matching `q`, in `q.sort_by` order — the website's units pages: no customer
        shaping, no caps. Physical filters run in SQL, the price filter here. A unit whose price may not be said is
        left out only when a price filter is set (it can't be checked); otherwise it is listed last, without a price.
        A flat for rent's price is its monthly rent."""
        async with self._db.session() as s:
            units = await UnitRepository(s).search_available(
                q, project_codes=shelf.projects, market=shelf.market, governorates=shelf.governorates,
                furnishing=shelf.furnishing, land_uses=shelf.land_uses, utilities=shelf.utilities)
        quotes = await self._pricing.quotes_for(units)
        low, high = q.budget_min_egp, q.budget_max_egp
        found: list[UnitDetails] = []
        for unit in units:
            price = quotes[unit.code].price_egp
            if price is None and (low is not None or high is not None):
                continue
            if price is not None and ((high is not None and price > high) or (low is not None and price < low)):
                continue
            found.append(unit_details(unit, quotes[unit.code]))
        return sorted(found, key=_BROWSE_KEYS[q.sort_by])

    async def details(self, unit_code: str) -> UnitDetails:
        async with self._db.session() as s:
            unit = await UnitRepository(s).get_by_code(unit_code)
        if unit is None or unit.building.phase.project.market not in AGENT_MARKETS:     # Daleel's tools only
            raise NotFound(f"مفيش وحدة بالكود {unit_code.strip().upper()} في المشروع.", unit_code=unit_code)
        quote = (await self._pricing.quotes_for([unit]))[unit.code]
        return unit_details(unit, quote)

    async def compare(self, unit_codes: list[str]) -> tuple[UnitDetails, ...]:
        codes = list(dict.fromkeys(c.strip().upper() for c in unit_codes))      # de-duplicate, keep order
        if not 2 <= len(codes) <= MAX_COMPARE:
            raise ValidationFailed(f"المقارنة بتكون بين 2 و{MAX_COMPARE} وحدات.", count=len(codes))
        async with self._db.session() as s:
            units = {u.code: u for u in await UnitRepository(s).get_many(codes)
                     if u.building.phase.project.market in AGENT_MARKETS}                  # Daleel's tools only
        missing = [c for c in codes if c not in units]
        if missing:
            raise NotFound(f"مش لاقي الوحدات دي: {', '.join(missing)}", missing=missing)
        quotes = await self._pricing.quotes_for(list(units.values()))
        return tuple(unit_details(units[c], quotes[c]) for c in codes)

    async def shelf_of(self, unit_code: str) -> Shelf:
        """The market a unit is listed in (a sold or unknown one: for sale) — "وحدات شبيهة" stays in it."""
        async with self._db.session() as s:
            unit = await UnitRepository(s).get_by_code(unit_code)
        return Shelf(market=unit.building.phase.project.market) if unit is not None else FOR_SALE

    async def details_many(self, unit_codes: list[str]) -> list[UnitDetails]:
        """The units among `unit_codes` that exist, in the same order, priced in one query — the chat's unit cards.
        An unknown code is skipped, not an error (the agent cards only codes a tool returned)."""
        codes = list(dict.fromkeys(c.strip().upper() for c in unit_codes))
        if not codes:
            return []
        async with self._db.session() as s:
            units = {u.code: u for u in await UnitRepository(s).get_many(codes)}
        quotes = await self._pricing.quotes_for(list(units.values()))
        return [unit_details(units[c], quotes[c]) for c in codes if c in units]
