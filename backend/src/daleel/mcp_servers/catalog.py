"""Catalog MCP server: search flats to buy, flats to rent and plots of land by the customer's needs, describe one
unit of any of them, compare a few of ONE kind.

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
from daleel.services.listings import ListingService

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


def build_catalog_server(catalog: CatalogService, listings: ListingService, *, auth: AuthProvider | None = None,
                         caller: Callable[[], Caller] = current_caller) -> FastMCP:
    mcp = FastMCP(
        name="daleel-catalog",
        instructions="Find, describe and compare AVAILABLE flats to buy, flats to rent and plots of land.",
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
        return SearchUnitsResult(result=result, instruction=_search_instruction(result))

    @mcp.tool(annotations=READ_ONLY)
    async def search_rentals(filters: RentSearch) -> SearchRentalsResult:
        """Search AVAILABLE flats FOR RENT (إيجار): monthly rent, furnishing, the shortest contract. Fill only what
        the customer stated. Returns the best few per project for THIS customer, each with its project and place."""
        result = await listings.search_rentals(filters, caller().customer_id)
        return SearchRentalsResult(result=result, instruction=_listing_instruction(result, _RENT_RULE))

    @mcp.tool(annotations=READ_ONLY)
    async def search_lands(filters: LandSearch) -> SearchLandsResult:
        """Search AVAILABLE plots of LAND (أراضي): area, use, utilities, total price. Fill only what the customer
        stated. Returns the best few per project for THIS customer, each with its project and place."""
        result = await listings.search_lands(filters, caller().customer_id)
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

    return mcp
