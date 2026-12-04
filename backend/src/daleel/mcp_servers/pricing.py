"""Pricing MCP server: the only way the LLM can learn a price, a payment plan or a fee.

Every result carries `instruction` — what the agent is allowed to say given the quote status — so the rule
"no number without an approved, valid source" is enforced by data, not by hoping the prompt is followed.
"""
from __future__ import annotations

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from pydantic import BaseModel, ConfigDict

from daleel.domain.pricing import FeeBreakdown, PaymentOptions, PriceQuote, QuoteStatus
from daleel.mcp_servers.errors import DomainErrorMiddleware
from daleel.mcp_servers.types import READ_ONLY, UnitCode
from daleel.services.pricing import PricingService

_INSTRUCTIONS: dict[QuoteStatus, str] = {
    QuoteStatus.OK: "Quote the figures exactly as given (no rounding, no estimates) and name the source list.",
    QuoteStatus.UNIT_UNAVAILABLE: ("This unit is not available. Do NOT state any price for it. Tell the customer "
                                   "it is no longer available and offer similar available units."),
    QuoteStatus.CONFLICTING_SOURCES: ("The price of this unit is under review. Do NOT state any number. Say the price "
                                      "is being confirmed and offer to connect a sales rep (reason: price_conflict)."),
    QuoteStatus.NO_SOURCE: ("No approved price list covers this unit today. Do NOT state any number. Offer to "
                            "connect a sales rep (reason: no_source)."),
}


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True)
    instruction: str


class UnitPriceResult(_Result):
    quote: PriceQuote


class PaymentPlansResult(_Result):
    options: PaymentOptions


class UnitFeesResult(_Result):
    breakdown: FeeBreakdown


def build_pricing_server(pricing: PricingService, *, auth: AuthProvider | None = None) -> FastMCP:
    mcp = FastMCP(
        name="daleel-pricing",
        instructions="Prices, payment plans and fees of Daleel project units. Numbers come only from these tools.",
        auth=auth,
        middleware=[DomainErrorMiddleware()],
        mask_error_details=True,
    )

    @mcp.tool(annotations=READ_ONLY)
    async def get_unit_price(unit_code: UnitCode) -> UnitPriceResult:
        """Current price of ONE unit. Call before saying any price. Obey `instruction` in the result."""
        quote = await pricing.quote(unit_code)
        return UnitPriceResult(quote=quote, instruction=_INSTRUCTIONS[quote.status])

    @mcp.tool(annotations=READ_ONLY)
    async def get_payment_plans(unit_code: UnitCode) -> PaymentPlansResult:
        """Payment plans allowed for ONE unit with down payment and installment amounts already calculated."""
        options = await pricing.payment_options(unit_code)
        return PaymentPlansResult(options=options, instruction=_INSTRUCTIONS[options.quote.status])

    @mcp.tool(annotations=READ_ONLY)
    async def get_unit_fees(unit_code: UnitCode) -> UnitFeesResult:
        """Extra fees for ONE unit (maintenance deposit, garage, club, admin...). Percent fees are pre-computed."""
        breakdown = await pricing.fees(unit_code)
        instruction = _INSTRUCTIONS[breakdown.quote.status]
        if not breakdown.quote.quotable:
            instruction += " Fixed-amount fees may still be stated; percentage fees may not."
        return UnitFeesResult(breakdown=breakdown, instruction=instruction)

    return mcp
