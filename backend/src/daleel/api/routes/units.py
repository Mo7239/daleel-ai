"""The units page: /units and /units/filters (anyone, signed in or not — browsing comes before signing up), and
one unit's page: /units/{code} (a signed-in customer: opening a unit asks for an account).

    GET /units?type=apartment_3br&price_max=9500000&garden=true&sort=price_asc&page=2
        type, phase, view   may repeat (any of them)        price_min/max, area_min/max, floor_min/max
        finishing           one of the two                  garden, ready   true / false / left out = either
        sort                price_asc (default), price_desc, area_desc, delivery_asc, or for_you ("الأنسب ليك":
                            signed in, the same units in the customer's order, each with its reason; a visitor gets
                            price_asc; flats for sale only)
        market              sale (default) or rent (batch R1: one market per page; a rent price is monthly)
        governorate, project   may repeat (any of them)     furnishing   a rental's (rent only)
        market=land         a plot's: land_use (may repeat), utilities (batch L1)
    GET /units/filters?market=rent
    GET /units/{code}/similar   "وحدات شبيهة" (anyone; signed in, a little of the customer's taste is mixed in)
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query
from pydantic import ValidationError

from daleel.api.deps import ContainerDep, CustomerDep, OptionalCustomerDep
from daleel.core.errors import ValidationFailed
from daleel.domain.catalog import SortBy, UnitSearch
from daleel.domain.enums import Finishing, Furnishing, Governorate, LandUse, Market, UnitTypeCode, Utilities, ViewType
from daleel.services.catalog import Shelf
from daleel.services.recommendations import SimilarOut
from daleel.services.unit_profile import UnitProfile
from daleel.services.units import PAGE_SIZE, UnitFilters, UnitPage

router = APIRouter(prefix="/units", tags=["units"])

BAD_FILTERS_AR = "الفلاتر مش مظبوطة: الحد الأدنى أكبر من الأقصى."
FOR_YOU = "for_you"
PAGES = (Market.SALE, Market.RENT, Market.LAND)                      # every market has its page (batch L1)


@router.get("")
async def list_units(
    c: ContainerDep,
    who: OptionalCustomerDep,
    unit_type: Annotated[list[UnitTypeCode], Query(alias="type")] = [],  # noqa: B006 (FastAPI copies defaults)
    phase: Annotated[list[str], Query(max_length=10)] = [],              # noqa: B006
    view: Annotated[list[ViewType], Query()] = [],                       # noqa: B006
    finishing: Finishing | None = None,
    price_min: Annotated[int | None, Query(gt=0)] = None,
    price_max: Annotated[int | None, Query(gt=0)] = None,
    area_min: Annotated[int | None, Query(gt=0)] = None,
    area_max: Annotated[int | None, Query(gt=0)] = None,
    floor_min: Annotated[int | None, Query(ge=0)] = None,
    floor_max: Annotated[int | None, Query(ge=0)] = None,
    garden: bool | None = None,
    ready: bool | None = None,
    sort: Annotated[str, Query(pattern=r"^(price_asc|price_desc|area_desc|delivery_asc|for_you)$")] = "price_asc",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=48)] = PAGE_SIZE,
    market: Market = Market.SALE,
    governorate: Annotated[list[Governorate], Query()] = [],             # noqa: B006
    project: Annotated[list[str], Query(max_length=20)] = [],            # noqa: B006
    furnishing: Furnishing | None = None,
    land_use: Annotated[list[LandUse], Query()] = [],                    # noqa: B006
    utilities: Utilities | None = None,
) -> UnitPage:
    try:
        q = UnitSearch(unit_types=unit_type, phases=phase, views=view, finishing=finishing,
                       budget_min_egp=price_min, budget_max_egp=price_max, area_min_m2=area_min,
                       area_max_m2=area_max, floor_min=floor_min, floor_max=floor_max, garden_required=garden,
                       ready_now=ready, sort_by=SortBy.PRICE_ASC if sort == FOR_YOU else SortBy(sort))
    except ValidationError as exc:                       # min above max: the only check the query types can't do
        raise ValidationFailed(BAD_FILTERS_AR, detail=str(exc)) from exc
    shelf = _shelf(market, governorate, project, furnishing, land_use, utilities)
    if sort == FOR_YOU and who is not None:                              # every market's page (batch R3)
        customer_id = who.subject_id
        return await c.units.page(q, page, page_size,
                                  order=lambda found: c.recommendations.order(customer_id, found, market),
                                  shelf=shelf)
    return await c.units.page(q, page, page_size, shelf=shelf)


@router.get("/filters")
async def unit_filters(c: ContainerDep, market: Market = Market.SALE) -> UnitFilters:
    if market not in PAGES:
        raise ValidationFailed("الصفحة دي لسه مش موجودة.")
    return await c.units.filters(market)


def _shelf(market: Market, governorates: list[Governorate], projects: list[str], furnishing: Furnishing | None,
           land_uses: list[LandUse], utilities: Utilities | None) -> Shelf:
    if market not in PAGES:
        raise ValidationFailed("الصفحة دي لسه مش موجودة.")
    if furnishing is not None and market is not Market.RENT:
        raise ValidationFailed("الفرش للإيجار بس.")
    if (land_uses or utilities is not None) and market is not Market.LAND:
        raise ValidationFailed("الاستخدام والمرافق للأراضي بس.")
    return Shelf(market=market, governorates=tuple(dict.fromkeys(governorates)),
                 projects=tuple(dict.fromkeys(p.strip().upper() for p in projects)), furnishing=furnishing,
                 land_uses=tuple(dict.fromkeys(land_uses)), utilities=utilities)


@router.get("/{code}/similar")
async def similar_units(code: Annotated[str, Path(min_length=1, max_length=20)], c: ContainerDep,
                        who: OptionalCustomerDep) -> SimilarOut:
    return await c.recommendations.similar(code, who.subject_id if who else None)


@router.get("/{code}")
async def unit_profile(code: Annotated[str, Path(min_length=1, max_length=20)], c: ContainerDep,
                       who: CustomerDep) -> UnitProfile:
    return await c.unit_profiles.profile(code, who.subject_id)
