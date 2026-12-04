"""Booking MCP server: viewing slots and bookings for the customer in the verified token.

Who books is never a tool argument — it comes from `caller()` (the token). The idempotency key is built here
from the conversation and the request, so a retried tool call can never create a second booking.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from daleel.core.errors import ValidationFailed
from daleel.domain.booking import BookingOutcome, BookingResult, BookingView, SlotView
from daleel.domain.enums import ActorType
from daleel.mcp_servers.auth import Caller, CallerProvider, current_caller, members_only
from daleel.mcp_servers.errors import DomainErrorMiddleware
from daleel.mcp_servers.types import READ_ONLY, BookingCode, UnitCode
from daleel.services.booking import BookingService

LocalTime = Annotated[datetime, Field(description="Cairo local date-time of the slot start, e.g. 2026-10-22T11:00")]

_DAY_NAMES = ("Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays")
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
_CANCEL = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True)
    instruction: str


class SlotsResult(_Result):
    unit_code: str                              # the unit these times are for (checked: an unknown code → NotFound)
    slots: tuple[SlotView, ...]


class BookingOutcomeResult(_Result):
    outcome: BookingOutcome


class BookingResultView(_Result):
    booking: BookingView


class MyViewingsResult(_Result):
    bookings: tuple[BookingView, ...]


def _outcome_instruction(o: BookingOutcome, svc: BookingService) -> str:
    rules = svc.rules
    closed = ", ".join(_DAY_NAMES[d] for d in rules.closed_weekdays) or "no day"
    alts = " Offer the alternative times listed (Cairo time)." if o.alternatives else " Ask for another time."
    existing = f" ({o.booking.code} on {o.booking.starts_at:%Y-%m-%d %H:%M})" if o.booking else ""
    match o.result:
        case BookingResult.BOOKED:
            return ("Confirm the booking to the customer: booking code, unit, day and time (Cairo). "
                    "Do not invent anything else about the visit.")
        case BookingResult.SLOT_NOT_OFFERED:
            return (f"No viewings at that time (sales center works {rules.open_hour}:00-{rules.close_hour}:00, "
                    f"closed on {closed})." + alts)
        case BookingResult.OUTSIDE_WINDOW:
            return (f"Viewings must be booked at least {rules.min_notice_hours} hours ahead and within "
                    f"{rules.horizon_days} days. Ask for a time inside that window.")
        case BookingResult.SLOT_FULL:
            return "That hour is fully booked." + alts
        case BookingResult.UNIT_TAKEN:
            return ("This unit already has a viewing at that hour. Never mention other customers." + alts)
        case BookingResult.CUSTOMER_BUSY:
            return f"The customer already has a viewing at that hour{existing}. Ask them to choose another time."
        case BookingResult.DUPLICATE_UNIT:
            return (f"The customer already has an upcoming viewing of this unit{existing}. "
                    "Offer to reschedule that booking instead of booking again.")
        case BookingResult.TOO_MANY_ACTIVE:
            return (f"The customer already holds the maximum of {rules.max_active_per_customer} upcoming viewings. "
                    "Offer to cancel or reschedule one of them first.")
        case BookingResult.UNIT_UNAVAILABLE:
            return "This unit is no longer available, so it can't be viewed. Offer similar available units."


def _key(caller: Caller, action: str, *parts: object) -> str:
    """Same conversation + same request → same key → the tool call is safe to retry."""
    if caller.conversation_id is None:
        raise ValidationFailed(reason="booking tools need a conversation id in the agent token")
    return ":".join([str(caller.conversation_id), action, *map(str, parts)])[:120]


def build_booking_server(bookings: BookingService, *, auth: AuthProvider | None = None,
                         caller: CallerProvider = current_caller) -> FastMCP:
    mcp = FastMCP(
        name="daleel-booking",
        instructions="Viewing appointments at the Daleel sales center for the signed-in customer.",
        auth=auth,
        middleware=[DomainErrorMiddleware()],
        mask_error_details=True,
    )

    @mcp.tool(annotations=READ_ONLY)
    async def list_viewing_slots(
        unit_code: UnitCode,
        from_date: date | None = None,
        days: Annotated[int, Field(ge=1, le=14)] = 7,
    ) -> SlotsResult:
        """Free viewing times (Cairo) for ONE unit. Call before proposing times; never invent a time."""
        slots = await bookings.free_slots(unit_code, from_date, days)
        note = "Offer a few of these times." if slots else "No free times in that range; try other dates."
        return SlotsResult(unit_code=unit_code.strip().upper(), slots=slots, instruction=note)

    @mcp.tool(annotations=_WRITE)
    async def book_viewing(unit_code: UnitCode, starts_at: LocalTime) -> BookingOutcomeResult:
        """Book a viewing. Call ONLY after the customer explicitly confirmed the unit, the day and the time."""
        who = members_only(caller())
        key = _key(who, "book", unit_code.strip().upper(), bookings.to_utc(starts_at).isoformat())
        outcome = await bookings.book(who.customer_id, unit_code, starts_at, idempotency_key=key,
                                      actor=ActorType.AGENT)
        return BookingOutcomeResult(outcome=outcome, instruction=_outcome_instruction(outcome, bookings))

    @mcp.tool(annotations=_WRITE)
    async def reschedule_viewing(booking_code: BookingCode, new_starts_at: LocalTime) -> BookingOutcomeResult:
        """Move one of the customer's bookings to another time (after the customer confirmed the new time)."""
        who = members_only(caller())
        key = _key(who, "move", booking_code.strip().upper(), bookings.to_utc(new_starts_at).isoformat())
        outcome = await bookings.reschedule(who.customer_id, booking_code, new_starts_at, idempotency_key=key,
                                            actor=ActorType.AGENT)
        return BookingOutcomeResult(outcome=outcome, instruction=_outcome_instruction(outcome, bookings))

    @mcp.tool(annotations=_CANCEL)
    async def cancel_viewing(booking_code: BookingCode) -> BookingResultView:
        """Cancel one of the customer's bookings (after the customer confirmed the cancellation)."""
        view = await bookings.cancel(members_only(caller()).customer_id, booking_code, actor=ActorType.AGENT)
        return BookingResultView(booking=view, instruction="Confirm the cancellation and offer to book another time.")

    @mcp.tool(annotations=READ_ONLY)
    async def get_my_viewings() -> MyViewingsResult:
        """The customer's upcoming viewings (code, unit, Cairo time)."""
        views = await bookings.upcoming(caller().customer_id)
        note = "List them with code, unit and time." if views else "The customer has no upcoming viewings."
        return MyViewingsResult(bookings=views, instruction=note)

    return mcp
