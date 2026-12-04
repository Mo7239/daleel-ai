"""The website's units page: a page of cards for the chosen filters, and the filters' choices from the real data.

Same catalog rules as the agent (CatalogService: only AVAILABLE units, the official price only when it may be said),
without the agent's per-customer shaping: the page shows everything that matches, 12 at a time. One page = one market
(batch R1): "الوحدات" (for sale) and "إيجار" (for rent, the price a monthly rent) never mix, and both filter by
governorate and project.
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ConfigDict

from daleel.domain.catalog import UnitDetails, UnitSearch
from daleel.domain.enums import Finishing, Furnishing, Governorate, LandUse, Market, UnitTypeCode, Utilities, ViewType
from daleel.domain.labels import FINISHING_AR, VIEW_AR
from daleel.domain.places import FURNISHING_AR, GOVERNORATE_AR, LAND_USE_AR, UTILITIES_AR
from daleel.services.cards import CardBuilder, UnitCard, Where
from daleel.services.catalog import FOR_SALE, CatalogService, Shelf

PAGE_SIZE = 12

# a customer's ordering of the units the filters found → (the same units, reordered; code → reason)
Ordering = Callable[[list[UnitDetails]], Awaitable[tuple[list[UnitDetails], dict[str, str]]]]


class UnitPage(BaseModel):
    """Output: one page of the units list."""
    items: list[UnitCard]
    total: int                          # all matches, every page
    page: int                           # 1-based
    pages: int                          # 0 when nothing matches
    page_size: int
    reasons: dict[str, str] = {}        # "الأنسب ليك" only: unit code → why it is high on THIS customer's list


class FilterOption(BaseModel):
    """One choice in a filter: what the URL sends (`value`), what the page shows (`label`), how many units have it."""
    model_config = ConfigDict(frozen=True)

    value: str
    label: str
    count: int


class NumberRange(BaseModel):
    model_config = ConfigDict(frozen=True)

    min: int
    max: int


class ProjectOption(BaseModel):
    """One project in the filter: its code, name, governorate (to narrow the list when one is chosen) and count."""
    model_config = ConfigDict(frozen=True)

    value: str
    label: str
    governorate: Governorate
    count: int


class UnitFilters(BaseModel):
    """Output: the filters panel, built from the available units (no number on the page is typed by hand)."""
    total: int                          # available units in all
    unit_types: list[FilterOption]
    phases: list[FilterOption]
    finishings: list[FilterOption]
    views: list[FilterOption]
    price: NumberRange | None           # over the units whose price may be said (None: none may)
    area: NumberRange | None
    floors: NumberRange | None
    # batch R1: the page's market, and where its units are (a governorate's projects come with it)
    market: Market = Market.SALE
    governorates: list[FilterOption] = []
    projects: list[ProjectOption] = []
    furnishings: list[FilterOption] = []             # rent only
    land_uses: list[FilterOption] = []               # lands only (batch L1)
    utilities: list[FilterOption] = []               # lands only


class UnitsService:
    def __init__(self, catalog: CatalogService, cards: CardBuilder) -> None:
        self._catalog = catalog
        self._cards = cards

    async def page(self, q: UnitSearch, page: int = 1, page_size: int = PAGE_SIZE,
                   order: Ordering | None = None, shelf: Shelf = FOR_SALE) -> UnitPage:
        """Input: the filters + sort, the page number, optionally a customer's ordering ("الأنسب ليك": the same
        units the filters found, reordered — never fewer) and the shelf (market, places). Output: that page."""
        found = await self._catalog.browse(q, shelf)
        reasons: dict[str, str] = {}
        if order is not None:
            found, reasons = await order(found)
        start = (page - 1) * page_size
        shown = found[start:start + page_size]
        return UnitPage(items=await self._cards.cards_for(shown), total=len(found), page=page,
                        pages=math.ceil(len(found) / page_size), page_size=page_size,
                        reasons={u.unit_code: reasons[u.unit_code] for u in shown if u.unit_code in reasons})

    async def filters(self, market: Market = Market.SALE) -> UnitFilters:
        units = await self._catalog.browse(UnitSearch(), Shelf(market=market))
        where = await self._cards.where_of([u.unit_code for u in units])
        return filters_of(units, where, market)


def filters_of(units: list[UnitDetails], where: dict[str, Where] | None = None,
               market: Market = Market.SALE) -> UnitFilters:
    """Input: the available units (of one market) and where each one is. Output: each filter's choices (in a fixed,
    sensible order) with their counts."""
    places = [w for w in (where or {}).values() if w.governorate is not None]
    governorates = Counter(w.governorate for w in places)
    projects = Counter((w.project, w.project_ar, w.governorate) for w in places)
    furnishings = Counter(w.rent.furnishing for w in places if w.rent)
    land_uses = Counter(w.land.land_use for w in places if w.land)
    utilities = Counter(w.land.utilities for w in places if w.land)
    types = Counter(u.unit_type for u in units)
    type_names = {u.unit_type: u.unit_type_ar for u in units}
    phases = Counter(u.phase_code for u in units)
    phase_names = {u.phase_code: u.phase_name_ar for u in units}
    finishings = Counter(u.finishing for u in units)
    views = Counter(u.view for u in units)
    prices = [u.price_egp for u in units if u.price_egp is not None]
    return UnitFilters(
        total=len(units),
        unit_types=[FilterOption(value=t.value, label=type_names[t], count=types[t])
                    for t in UnitTypeCode if t in types],
        phases=[FilterOption(value=p, label=phase_names[p], count=phases[p]) for p in sorted(phases)],
        finishings=[FilterOption(value=f.value, label=FINISHING_AR[f], count=finishings[f])
                    for f in Finishing if f in finishings],
        views=[FilterOption(value=v.value, label=VIEW_AR[v], count=views[v]) for v in ViewType if v in views],
        price=NumberRange(min=min(prices), max=max(prices)) if prices else None,
        area=NumberRange(min=math.floor(min(u.area_m2 for u in units)), max=math.ceil(max(u.area_m2 for u in units)))
        if units else None,
        floors=NumberRange(min=min(u.floor for u in units), max=max(u.floor for u in units)) if units else None,
        market=market,
        governorates=[FilterOption(value=g.value, label=GOVERNORATE_AR[g], count=governorates[g])
                      for g in Governorate if g in governorates],
        projects=[ProjectOption(value=code, label=name, governorate=g, count=n)
                  for (code, name, g), n in sorted(projects.items(), key=lambda kv: kv[0][1])],
        furnishings=[FilterOption(value=f.value, label=FURNISHING_AR[f], count=furnishings[f])
                     for f in Furnishing if f in furnishings],
        land_uses=[FilterOption(value=x.value, label=LAND_USE_AR[x], count=land_uses[x])
                   for x in LandUse if x in land_uses],
        utilities=[FilterOption(value=x.value, label=UTILITIES_AR[x], count=utilities[x])
                   for x in Utilities if x in utilities])

