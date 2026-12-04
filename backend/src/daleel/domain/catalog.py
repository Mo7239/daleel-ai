"""Catalog DTOs: the search the LLM fills in (structured output) and what comes back.

The model turns the customer's words into `UnitSearch` fields; nothing here parses free text.
Every result carries its price status from PricingService, so a search never leaks a blocked price.
What the model can NOT control lives in the service, read from the CRM: the project scope, rejected units, and
how many cards come back (at most PER_PROJECT per project, MAX_CARDS in total).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, model_validator

from daleel.domain.crm import FloorPref
from daleel.domain.enums import ConstructionStatus, Finishing, PreferenceField, UnitStatus, UnitTypeCode, ViewType
from daleel.domain.pricing import QuoteStatus

Area = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]

PER_PROJECT = 3                       # best units shown per project
MAX_CARDS = 9                         # best units shown in total (many projects → the best projects first)
MAX_EXCLUDE = 30
ALTERNATIVE_BUDGET_STRETCH = 0.10     # nothing within budget → nearest units at most 10% above it

# what each floor preference means in this project's buildings (floors 0-7)
FLOOR_BANDS: dict[FloorPref, tuple[int, int | None]] = {
    FloorPref.GROUND: (0, 0), FloorPref.LOW: (1, 2), FloorPref.MIDDLE: (3, 4), FloorPref.HIGH: (5, None),
}


class SortBy(StrEnum):
    BEST_MATCH = "best_match"         # most saved preferences first, then closest under the budget (else cheapest)
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"
    AREA_DESC = "area_desc"
    DELIVERY_ASC = "delivery_asc"


class UnitSearch(BaseModel):
    """Filters the agent extracted from the conversation. Leave a field empty when the customer didn't say it."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    unit_types: list[UnitTypeCode] = Field(default_factory=list, description="Any of these types")
    budget_max_egp: int | None = Field(None, gt=0, description="Total price ceiling in EGP")
    budget_min_egp: int | None = Field(None, gt=0)
    phases: list[str] = Field(default_factory=list, description="Phase codes, e.g. ['P1']")
    ready_now: bool | None = Field(None, description="True = only phases ready for immediate delivery")
    delivery_by: date | None = Field(None, description="Delivered on or before this date")
    views: list[ViewType] = Field(default_factory=list)
    finishing: Finishing | None = None
    floor_min: int | None = Field(None, ge=0)
    floor_max: int | None = Field(None, ge=0)
    garden_required: bool | None = None
    area_min_m2: int | None = Field(None, gt=0)
    area_max_m2: int | None = Field(None, gt=0)
    sort_by: SortBy = Field(SortBy.BEST_MATCH, description="best_match unless the customer asked e.g. cheapest "
                                                            "(price_asc) or biggest (area_desc)")
    exclude_codes: list[str] = Field(default_factory=list, max_length=MAX_EXCLUDE,
                                     description="Units already presented, when the customer asks to see MORE")

    @model_validator(mode="after")
    def _ranges(self) -> UnitSearch:
        for low, high, name in ((self.budget_min_egp, self.budget_max_egp, "budget"),
                                (self.floor_min, self.floor_max, "floor"),
                                (self.area_min_m2, self.area_max_m2, "area")):
            if low is not None and high is not None and low > high:
                raise ValueError(f"{name}: min is greater than max")
        object.__setattr__(self, "exclude_codes", list(dict.fromkeys(c.strip().upper() for c in self.exclude_codes)))
        return self

    @property
    def needs_price(self) -> bool:
        """Unpriced units can't be checked against a budget or ranked by price → they are left out (not guessed)."""
        return self.budget_max_egp is not None or self.budget_min_egp is not None or self.sort_by in (
            SortBy.BEST_MATCH, SortBy.PRICE_ASC, SortBy.PRICE_DESC)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class UnitSummary(_Frozen):
    unit_code: str
    unit_type: UnitTypeCode
    unit_type_ar: str
    bedrooms: int
    phase_code: str
    phase_name_ar: str
    construction_status: ConstructionStatus
    building: str
    floor: int
    area_m2: Area
    garden_m2: Area
    view: ViewType
    finishing: Finishing
    delivery_date: date
    price_status: QuoteStatus
    price_egp: int | None                # only when price_status is OK (the offer price while an offer is live)
    list_price_egp: int | None = None    # a live offer: the price without it
    offer_pct: float | None = None       # …how much off
    offer_ends_on: date | None = None    # …its last day


class UnitDetails(UnitSummary):
    status: UnitStatus
    bathrooms: int
    construction_pct: int
    price_list_version: str | None


class UnitMatch(UnitSummary):
    """A search hit, with why it fits THIS customer."""
    matched: tuple[PreferenceField, ...]  # saved preferences (not sent as filters) this unit satisfies
    previously_shown: bool                # already presented to the customer (and not rejected)


class AlternativeUnit(UnitMatch):
    """Nothing matched the budget: this unit matches everything else and costs a little more."""
    over_budget_egp: int                 # price - budget_max_egp (> 0)


class ProjectGroup(_Frozen):
    project_code: str
    project_name_ar: str
    total_matches: int                   # in this project, before the PER_PROJECT cut
    units: tuple[UnitMatch, ...]         # the best ≤ PER_PROJECT, best first


class SearchResult(_Frozen):
    """Grouped by project (one group per project with matches), best project first."""
    project_scope: str | None            # the customer limited the search to this project (from the CRM)
    governorate_scope: str | None = None  # …or to this governorate (Arabic name; the agent phase)
    total_matches: int                   # all groups, before the cuts
    groups: tuple[ProjectGroup, ...]
    projects_not_shown: tuple[str, ...]  # projects with matches left out by MAX_CARDS
    excluded_rejected: int               # matched, but the customer rejected them before → never re-offered
    excluded_unpriced: int               # matched every filter but have no quotable price (budget can't be checked)
    alternatives: tuple[AlternativeUnit, ...]   # only when total_matches == 0 and a budget was given

    @property
    def units(self) -> tuple[UnitMatch, ...]:
        return tuple(u for g in self.groups for u in g.units)
