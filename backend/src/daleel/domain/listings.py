"""Flats for rent and plots of land for Daleel (the agent phase): the searches the LLM fills in and what comes back.

Like `UnitSearch`, the model only turns the customer's words into fields; nothing here parses free text. What it
can NOT control lives in the service, read from the CRM: the project or governorate scope, rejected units, and how
many come back (at most PER_PROJECT per project, MAX_CARDS in total).

Every listing says which project it is in and where, so a reply can always name both ("RR-001 في ريحانة").
A flat for rent's price is its MONTHLY rent and has no payment plans; a plot's price is its TOTAL.
"""
from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from daleel.domain.catalog import MAX_EXCLUDE, Area, UnitDetails
from daleel.domain.enums import (
    Finishing,
    Furnishing,
    LandPapers,
    LandUse,
    Market,
    UnitStatus,
    UnitTypeCode,
    Utilities,
    ViewType,
)
from daleel.domain.pricing import QuoteStatus


class ListingSort(StrEnum):
    BEST_MATCH = "best_match"           # closest under the budget when one is given, else cheapest
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"
    AREA_DESC = "area_desc"
    AVAILABLE_ASC = "available_asc"     # available soonest


class _Search(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sort_by: ListingSort = Field(ListingSort.BEST_MATCH, description="best_match unless the customer asked e.g. "
                                                                      "cheapest (price_asc) or biggest (area_desc)")
    exclude_codes: list[str] = Field(default_factory=list, max_length=MAX_EXCLUDE,
                                     description="Units already presented, when the customer asks to see MORE")

    def _check(self, *pairs: tuple[int | None, int | None, str]) -> None:
        for low, high, name in pairs:
            if low is not None and high is not None and low > high:
                raise ValueError(f"{name}: min is greater than max")
        object.__setattr__(self, "exclude_codes", list(dict.fromkeys(c.strip().upper() for c in self.exclude_codes)))

    def _needs_price(self, low: int | None, high: int | None) -> bool:
        """A listing without a quotable price can't be checked against a budget or ranked by price: left out."""
        return low is not None or high is not None or self.sort_by in (
            ListingSort.BEST_MATCH, ListingSort.PRICE_ASC, ListingSort.PRICE_DESC)


class RentSearch(_Search):
    """Filters for flats FOR RENT. Leave a field empty when the customer didn't say it."""
    unit_types: list[UnitTypeCode] = Field(default_factory=list, description="Any of these types")
    rent_max_egp: int | None = Field(None, gt=0, description="Monthly rent ceiling in EGP")
    rent_min_egp: int | None = Field(None, gt=0)
    deposit_max_egp: int | None = Field(None, gt=0, description="The most the customer can pay as the deposit "
                                                                 "(التأمين) — only when they said so")
    furnishings: list[Furnishing] = Field(default_factory=list, description="Any of these (empty = any)")
    months_max: int | None = Field(None, ge=1, le=60, description="The longest contract the customer accepts, in "
                                                                  "months: flats needing a longer one are left out")
    available_by: date | None = Field(None, description="Available on or before this date")
    area_min_m2: int | None = Field(None, gt=0)

    @model_validator(mode="after")
    def _ranges(self) -> RentSearch:
        self._check((self.rent_min_egp, self.rent_max_egp, "rent"))
        return self

    @property
    def needs_price(self) -> bool:
        return self._needs_price(self.rent_min_egp, self.rent_max_egp)


class LandSearch(_Search):
    """Filters for plots of LAND. Leave a field empty when the customer didn't say it."""
    land_uses: list[LandUse] = Field(default_factory=list, description="Any of these uses (empty = any)")
    utilities: Utilities | None = Field(None, description="Only when the customer requires it (usually 'full')")
    area_min_m2: int | None = Field(None, gt=0)
    area_max_m2: int | None = Field(None, gt=0)
    budget_max_egp: int | None = Field(None, gt=0, description="Total price ceiling in EGP")
    budget_min_egp: int | None = Field(None, gt=0)

    @model_validator(mode="after")
    def _ranges(self) -> LandSearch:
        self._check((self.budget_min_egp, self.budget_max_egp, "budget"),
                    (self.area_min_m2, self.area_max_m2, "area"))
        return self

    @property
    def needs_price(self) -> bool:
        return self._needs_price(self.budget_min_egp, self.budget_max_egp)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ListingPlace(_Frozen):
    """Which project a listing is in, and where — said with every listing, so the customer always knows."""
    project_code: str                   # "RR"
    project_name_ar: str                # "ريحانة"
    place_ar: str                       # "المنصورة، الدقهلية"


class RentalListing(_Frozen):
    unit_code: str
    unit_type: UnitTypeCode
    unit_type_ar: str
    bedrooms: int
    bathrooms: int
    floor: int
    area_m2: Area
    view: ViewType
    finishing: Finishing
    furnishing: Furnishing
    furnishing_ar: str                  # "مفروشة"
    price_status: QuoteStatus
    monthly_rent_egp: int | None        # only when price_status is OK
    deposit_egp: int                    # "التأمين": an amount set per flat
    min_months: int                     # the shortest contract
    available_from: date
    previously_shown: bool = False      # already presented to the customer (and not rejected)


class LandListing(_Frozen):
    unit_code: str
    area_m2: Area
    land_use: LandUse
    land_use_ar: str                    # "سكني"
    build_ratio_pct: int
    floors_above_ground: int            # 4 → "أرضي + 4"
    frontage_m: Area
    street_width_m: Area
    facades: int                        # 2 = ناصية
    utilities: Utilities
    utilities_ar: str
    papers: LandPapers
    papers_ar: str
    price_status: QuoteStatus
    price_egp: int | None               # the TOTAL, only when price_status is OK
    price_per_m2_egp: int | None        # the total ÷ the area, rounded
    available_from: date
    previously_shown: bool = False


class RentalGroup(ListingPlace):
    total_matches: int                  # in this project, before the PER_PROJECT cut
    units: tuple[RentalListing, ...]


class LandGroup(ListingPlace):
    total_matches: int
    units: tuple[LandListing, ...]


class _Result(_Frozen):
    project_scope: str | None           # the search was limited to this project (the customer's, from the CRM)
    governorate_scope: str | None       # …or to this governorate (Arabic name)
    total_matches: int
    projects_not_shown: tuple[str, ...]
    excluded_rejected: int              # matched, but the customer rejected them before → never re-offered
    excluded_unpriced: int              # matched every filter but have no quotable price


class RentalResult(_Result):
    """Grouped by project, best project first."""
    groups: tuple[RentalGroup, ...]
    alternatives: tuple[RentalGroup, ...] = ()     # nothing within the rent ceiling: the nearest above it (≤ 10%)


class LandResult(_Result):
    groups: tuple[LandGroup, ...]
    alternatives: tuple[LandGroup, ...] = ()


class RentalDetails(RentalListing, ListingPlace):
    market: Market = Market.RENT
    status: UnitStatus
    price_list_version: str | None


class LandDetails(LandListing, ListingPlace):
    market: Market = Market.LAND
    status: UnitStatus
    price_list_version: str | None


class Comparison(_Frozen):
    """2-4 units of ONE market side by side (a flat to buy is never compared with a flat to rent or a plot)."""
    market: Market
    sale: tuple[UnitDetails, ...] = ()
    rentals: tuple[RentalDetails, ...] = ()
    lands: tuple[LandDetails, ...] = ()
