"""Catalog MCP server: search flats to buy, flats to rent and plots of land by the customer's needs, describe one
unit of any of them, compare a few of ONE kind — and the inside of a flat from its plan (batch T1b): its rooms, and
the way from one room to another, turn by turn.

The LLM fills `UnitSearch` from what the customer said (structured output); the server never interprets text.
Who the search is for comes from the token: the service reads that customer's project scope, rejected and shown
units from the CRM, so the model can neither widen the scope nor re-offer a rejected unit. Every rental and plot
says which project it is in and where; a flat for rent's price is monthly and has no payment plans.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from pydantic import BaseModel, ConfigDict, Field

from daleel.domain.catalog import SearchResult, UnitDetails, UnitSearch
from daleel.domain.enums import Market, UnitStatus
from daleel.domain.listings import (
    Comparison,
    LandDetails,
    LandResult,
    LandSearch,
    RentalDetails,
    RentalResult,
    RentSearch,
)
from daleel.mcp_servers.auth import Caller, current_caller
from daleel.mcp_servers.errors import DomainErrorMiddleware
from daleel.mcp_servers.types import READ_ONLY, UnitCode
from daleel.services.catalog import MAX_COMPARE, CatalogService
from daleel.services.flat_inside import InsideDesk, UnitInside, UnitRoute
from daleel.services.listings import ListingService
from daleel.services.search_trail import SearchTrail

_PRICE_RULE = ("Only state price_egp when price_status is 'ok'. For any other status say nothing about that unit's "
               "price (use get_unit_price for the exact instruction).")
_RENT_RULE = ("A flat for RENT: monthly_rent_egp is per month (say \"في الشهر\"); only state it when price_status is "
              "'ok'. Its deposit (التأمين), shortest contract (min_months) and furnishing are its own terms. It has "
              "NO payment plans and NO purchase fees: never call get_unit_price, get_payment_plans or get_unit_fees "
              "for it. available_from = \"متاحة من\".")
_LAND_RULE = ("A plot of LAND: price_egp is the TOTAL and price_per_m2_egp the price per m² (both from here; only when "
              "price_status is 'ok'). It has no payment plans in our tools: booking terms (e.g. the booking deposit) "
              "come from search_knowledge with its unit code. available_from = \"متاحة من\".")
_NAME_RULE = "Name each unit with its code AND its project (\"RR-001 في ريحانة\") whenever you give one of its facts."
_INSIDE_RULE = ("Answer about the inside of this unit ONLY from these facts. Room areas are approximate: say \"حوالي\" "
                "with the figure as given. indoor_area_m2 is the rooms' floors, smaller than the unit's sold area "
                "(get_unit_details): never present it as the unit's area. Which room is bigger, or the rooms in "
                "order of size, may be read from the figures; a difference or a sum is never stated (no figure of "
                "your own). The plan has no real compass: never say a room faces north/south/east/west or sees the "
                "garden or the street from it (the unit's view is in get_unit_details). The furniture and finishes "
                "of the 3D tour are for illustration (note_ar). To explain how to walk from one room to another, "
                "call get_route_in_unit.")
_ROUTE_RULE = ("Tell the walk leg by leg, in order, in short spoken Egyptian Arabic, like a guide walking beside "
               "them. Each leg: head_ar (which way to go first), walk_m, then the doorway (through_ar) on "
               "door_side_ar, into into_ar — e.g. \"لف شمال وامشي حوالي 4 متر، هتلاقي الفتحة قدامك وهي توديك "
               "للطرقة. جوه الطرقة لف يمين وامشي حوالي 3 متر، وباب أوضة النوم الرئيسية هيبقى على إيدك الشمال\". "
               "Use head_ar and door_side_ar exactly as given and never swap or reinterpret left and right; a leg "
               "whose head_ar is null: don't say which way to head, only the doorway's side and the room. Metres as "
               "given, with \"حوالي\". Never use compass directions.")


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True)
    instruction: str


class SearchUnitsResult(_Result):
    result: SearchResult


class CompareUnitsResult(_Result):
    units: tuple[UnitDetails, ...] | tuple[RentalDetails, ...] | tuple[LandDetails, ...]


class SearchRentalsResult(_Result):
    result: RentalResult


class SearchLandsResult(_Result):
    result: LandResult


class ListingDetailsResult(_Result):
    unit: UnitDetails | RentalDetails | LandDetails


class UnitLayoutResult(_Result):
    inside: UnitInside


class UnitRouteResult(_Result):
    route: UnitRoute


RoomName = Annotated[str, Field(min_length=2, max_length=40,
                                description="A room's key from get_unit_layout (e.g. kitchen) or its Arabic name; "
                                            "in the 3D tour, the room in <tour>")]
Facing = Annotated[float | None, Field(ge=0, le=1,
                                       description="ONLY the facing value in <tour>, and only when from_room is the "
                                                   "room in <tour>; otherwise leave it empty")]


def _scope_parts(project_scope: str | None, governorate_scope: str | None, total: int) -> list[str]:
    parts: list[str] = []
    if project_scope:
        parts.append(f"The customer limited the search to project {project_scope}: never suggest another project. "
                     "If they ask to look elsewhere, first save_preferences(project=dont_care), then search again.")
    elif governorate_scope:
        parts.append(f"The customer limited the search to {governorate_scope}: never offer units elsewhere. If they "
                     "ask to look elsewhere, first save_preferences(governorate=dont_care), then search again.")
        if total == 0:
            parts.append(f"Nothing matches in {governorate_scope}: say so plainly, then give a short general picture "
                         "from <projects> (which projects we have, their market and place — names only, no unit "
                         "codes, no figures) and ask ONE question: another governorate, or a specific project?")
    return parts


def _search_instruction(r: SearchResult) -> str:
    parts = _scope_parts(r.project_scope, r.governorate_scope, r.total_matches)
    if r.total_matches == 0:
        if r.alternatives:
            parts.append("No available unit matches ALL these filters within the budget. Do NOT invent units. Offer "
                         "these nearest alternatives honestly, saying for each how much above the budget it is "
                         "(over_budget_egp), then ask whether they can stretch or relax ONE requirement.")
        else:
            parts.append("No available unit matches ALL these filters. Do NOT invent units. Tell the customer, then "
                         "ask which ONE requirement they are flexible on (e.g. budget, phase, view) and search again.")
    else:
        parts.append("Present these units grouped by project, naming each project (codes exactly as given). Say why "
                     "a unit fits only from its `matched` list. A unit with previously_shown=true was shown before: "
                     "say so instead of presenting it as new.")
        for g in r.groups:
            if g.total_matches > len(g.units):
                parts.append(f"{g.total_matches - len(g.units)} more match in {g.project_code}; offer to show them "
                             "(search again with exclude_codes = the codes already presented).")
        if r.projects_not_shown:
            parts.append(f"More matches exist in: {', '.join(r.projects_not_shown)}; offer them.")
    if r.excluded_rejected:
        parts.append(f"{r.excluded_rejected} matching unit(s) were rejected by the customer before and are hidden; "
                     "never offer them again.")
    parts.append(_PRICE_RULE)
    return " ".join(parts)


def _listing_instruction(r: RentalResult | LandResult, rule: str) -> str:
    parts = _scope_parts(r.project_scope, r.governorate_scope, r.total_matches)
    if r.total_matches == 0:
        if r.alternatives:
            parts.append("Nothing matches ALL these filters within the budget. Do NOT invent units. Offer these "
                         "nearest alternatives honestly (they cost a little more), then ask whether they can stretch "
                         "or relax ONE requirement.")
        elif not r.governorate_scope:
            parts.append("Nothing matches ALL these filters. Do NOT invent units. Tell the customer, then ask which "
                         "ONE requirement they are flexible on and search again.")
    else:
        parts.append("Present these grouped by project, naming each project and its place (codes exactly as given). "
                     "A unit with previously_shown=true was shown before: say so instead of presenting it as new.")
        for g in r.groups:
            if g.total_matches > len(g.units):
                parts.append(f"{g.total_matches - len(g.units)} more match in {g.project_code}; offer to show them "
                             "(search again with exclude_codes = the codes already presented).")
        if r.projects_not_shown:
            parts.append(f"More matches exist in: {', '.join(r.projects_not_shown)}; offer them.")
    if r.excluded_rejected:
        parts.append(f"{r.excluded_rejected} matching unit(s) were rejected by the customer before and are hidden; "
                     "never offer them again.")
    parts.extend([rule, _NAME_RULE])
    return " ".join(parts)


def _details_rule(unit: UnitDetails | RentalDetails | LandDetails) -> str:
    if isinstance(unit, RentalDetails):
        return f"{_RENT_RULE} {_NAME_RULE}"
    if isinstance(unit, LandDetails):
        return f"{_LAND_RULE} {_NAME_RULE}"
    return _PRICE_RULE


def _route_instruction(r: UnitRoute) -> str:
    if r.already_there:
        return f"The customer is already in {r.to_ar}: say so."
    start = ("It starts at the flat's own door: say so (\"من باب الشقة…\")." if r.from_flat_door else
             "" if r.facing_known else "Where the customer is looking is unknown, so the first leg has no head_ar.")
    return f"{_ROUTE_RULE} {start}".strip()


def build_catalog_server(catalog: CatalogService, listings: ListingService, inside: InsideDesk, *,
                         auth: AuthProvider | None = None, caller: Callable[[], Caller] = current_caller,
                         trail: SearchTrail | None = None) -> FastMCP:
    """`trail` (batch R4): each search also notes, for the recommender, which market the customer asked for — the
    model sees nothing of it (same tools, same results)."""

    async def note(market: Market, tool: str) -> None:
        if trail is not None:
            await trail.searched(caller().customer_id, market, tool)

    mcp = FastMCP(
        name="daleel-catalog",
        instructions="Find, describe and compare AVAILABLE flats to buy, flats to rent and plots of land; the "
                     "inside of a flat from its plan.",
        auth=auth,
        middleware=[DomainErrorMiddleware()],
        mask_error_details=True,
    )

    @mcp.tool(annotations=READ_ONLY)
    async def search_units(filters: UnitSearch) -> SearchUnitsResult:
        """Search AVAILABLE units TO BUY (تمليك). Fill only the filters the customer actually stated; leave the rest
        empty. Returns the best few per project for THIS customer (their project or governorate choice and
        rejections are applied). Flats to rent: search_rentals. Land: search_lands."""
        result = await catalog.search(filters, caller().customer_id)
        await note(Market.SALE, "search_units")
        return SearchUnitsResult(result=result, instruction=_search_instruction(result))

    @mcp.tool(annotations=READ_ONLY)
    async def search_rentals(filters: RentSearch) -> SearchRentalsResult:
        """Search AVAILABLE flats FOR RENT (إيجار): monthly rent, furnishing, the shortest contract. Fill only what
        the customer stated. Returns the best few per project for THIS customer, each with its project and place."""
        result = await listings.search_rentals(filters, caller().customer_id)
        await note(Market.RENT, "search_rentals")
        return SearchRentalsResult(result=result, instruction=_listing_instruction(result, _RENT_RULE))

    @mcp.tool(annotations=READ_ONLY)
    async def search_lands(filters: LandSearch) -> SearchLandsResult:
        """Search AVAILABLE plots of LAND (أراضي): area, use, utilities, total price. Fill only what the customer
        stated. Returns the best few per project for THIS customer, each with its project and place."""
        result = await listings.search_lands(filters, caller().customer_id)
        await note(Market.LAND, "search_lands")
        return SearchLandsResult(result=result, instruction=_listing_instruction(result, _LAND_RULE))

    @mcp.tool(annotations=READ_ONLY)
    async def get_unit_details(unit_code: UnitCode) -> ListingDetailsResult:
        """Full facts of ONE unit of any kind (to buy, to rent, a plot; any status), including whether it is still
        available."""
        unit = await listings.details(unit_code)
        available = unit.status is UnitStatus.AVAILABLE
        note = "" if available else " This unit is NOT available: say so and offer alternatives."
        return ListingDetailsResult(unit=unit, instruction=_details_rule(unit) + note)

    @mcp.tool(annotations=READ_ONLY)
    async def compare_units(
        unit_codes: Annotated[list[UnitCode], Field(min_length=2, max_length=MAX_COMPARE)],
    ) -> CompareUnitsResult:
        """Side-by-side facts of 2-4 units of the SAME kind the customer is considering (never a flat to buy with
        a flat to rent or a plot)."""
        found: Comparison = await listings.compare(unit_codes)
        rule = {Market.SALE: _PRICE_RULE, Market.RENT: f"{_RENT_RULE} {_NAME_RULE}",
                Market.LAND: f"{_LAND_RULE} {_NAME_RULE}"}[found.market]
        units = found.sale or found.rentals or found.lands
        return CompareUnitsResult(units=units, instruction="Compare only on the facts given. " + rule)

    @mcp.tool(annotations=READ_ONLY)
    async def get_unit_layout(unit_code: UnitCode) -> UnitLayoutResult:
        """The INSIDE of one flat, from its plan: every room with its area, its windows, the rooms its doors open
        to, the room the flat's own door opens into, and bathrooms private to a bedroom. For questions about the
        rooms: their sizes, what is next to what, comparing rooms, which room suits what."""
        return UnitLayoutResult(inside=await inside.inside(unit_code), instruction=_INSIDE_RULE)

    @mcp.tool(annotations=READ_ONLY)
    async def get_route_in_unit(unit_code: UnitCode, to_room: RoomName, from_room: RoomName | None = None,
                                facing: Facing = None) -> UnitRouteResult:
        """How to walk inside one flat to a room, doorway by doorway, with how far and which way (left, right,
        ahead) when known. from_room empty = from the flat's own door. In the 3D tour: from_room = the room in
        <tour> and facing = its facing, so left and right are the customer's own."""
        found = await inside.route(unit_code, to_room, from_room, facing)
        return UnitRouteResult(route=found, instruction=_route_instruction(found))

    return mcp
