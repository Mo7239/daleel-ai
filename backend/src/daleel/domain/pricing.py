"""Pricing DTOs — what the PricingService returns (and what the pricing MCP tools will expose).

Every money figure travels WITH its status and source, so nothing downstream can show a number
without knowing whether it is allowed to.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, PlainSerializer

from daleel.domain.enums import FeeRecurrence, InstallmentFrequency, UnitStatus

# exact Decimal inside Python; a plain JSON number on the wire (not a regex-validated string)
Percent = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]


class QuoteStatus(StrEnum):
    OK = "ok"                                    # one approved, valid price — may be quoted
    UNIT_UNAVAILABLE = "unit_unavailable"        # sold / reserved: never quote, offer alternatives
    CONFLICTING_SOURCES = "conflicting_sources"  # an unresolved source disagrees: abstain + handoff
    NO_SOURCE = "no_source"                      # no approved, valid list covers this unit today


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class PriceSource(_Frozen):
    price_list_version: str
    title_ar: str
    valid_until: date | None


class OfferTerms(_Frozen):
    """A live offer on the unit ("العروض"): `price_egp` on the quote is already the offer price."""
    code: str                                    # "OF-4QT2"
    discount_pct: Percent                        # how much off the list price (5.0)
    list_price_egp: int                          # the price without the offer (shown struck through)
    ends_on: date | None                         # the last day of the offer


class PriceQuote(_Frozen):
    unit_code: str
    status: QuoteStatus
    unit_status: UnitStatus
    price_egp: int | None = None                 # set ONLY when status is OK — the offer price while one is live
    source: PriceSource | None = None            # set ONLY when status is OK
    offer: OfferTerms | None = None              # a live offer lowered `price_egp` (only when status is OK)

    @property
    def quotable(self) -> bool:
        return self.status is QuoteStatus.OK


class PlanOption(_Frozen):
    plan_code: str
    name_ar: str
    discount_pct: Percent
    net_price_egp: int
    down_payment_pct: Percent
    down_payment_egp: int
    years: int
    frequency: InstallmentFrequency
    installments_count: int
    installment_egp: int                         # 0 for cash


class PaymentOptions(_Frozen):
    quote: PriceQuote
    plans: tuple[PlanOption, ...] = ()           # empty unless the quote is OK


class FeeItem(_Frozen):
    code: str
    name_ar: str
    recurrence: FeeRecurrence
    optional: bool
    percent: Percent | None
    amount_egp: int | None                       # fixed fee, or percent × quoted price (None if not quotable)
    note_ar: str | None


class FeeBreakdown(_Frozen):
    quote: PriceQuote
    fees: tuple[FeeItem, ...]
