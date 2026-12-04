"""Viewings from the unit page (a signed-in customer; who books comes from the token, never the body).

    GET  /units/{code}/availability   the calendar: every day of the booking window, every slot, why a slot can't be
                                      chosen, and the customer's existing viewing of this unit
    POST /bookings                    book one slot. 201 = booked (200 when the same request was replayed: nothing
                                      new). 200 with booked=false = a refusal to act on (message + nearest free times)
                                      429 = too many tries. The confirmation email goes out after the answer.
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Path, Query, Response
from pydantic import BaseModel, Field

from daleel.api.deps import ContainerDep, CustomerDep
from daleel.services.viewings import Availability, BookingReply

router = APIRouter(tags=["bookings"])


class BookingIn(BaseModel):
    """Input: the slot to book, as the calendar sent it."""
    unit_code: str = Field(min_length=1, max_length=20)
    starts_at: datetime                                  # Cairo time with its offset (a bare time is read as Cairo)
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")  # one per booking window


@router.get("/units/{code}/availability")
async def availability(code: Annotated[str, Path(min_length=1, max_length=20)], c: ContainerDep,
                       who: CustomerDep,
                       replacing: Annotated[str | None, Query(max_length=20)] = None) -> Availability:
    """`replacing` = a booking code being moved (حجوزاتي): its own hour shows as free again."""
    return await c.viewings.availability(code, who.subject_id, replacing)


@router.post("/bookings")
async def book(body: BookingIn, c: ContainerDep, who: CustomerDep, response: Response,
               tasks: BackgroundTasks) -> BookingReply:
    reply = await c.viewings.book(who.subject_id, body.unit_code, body.starts_at, body.idempotency_key)
    if reply.booked and not reply.replayed:
        response.status_code = 201
        if reply.viewing is not None:
            tasks.add_task(c.viewings.send_confirmation, who.subject_id, reply.viewing)
    return reply
