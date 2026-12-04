"""Viewing-booking DTOs.

A booking attempt never raises for an expected business outcome (slot full, unit taken...): it returns a
`BookingOutcome` whose status says what happened and what to offer instead. Exceptions are kept for real errors
(unknown unit, booking that isn't yours).
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from daleel.domain.enums import BookingStatus


class BookingResult(StrEnum):
    BOOKED = "booked"                            # done (or the same request replayed: `replayed=True`)
    SLOT_NOT_OFFERED = "slot_not_offered"        # no viewing at that time (closed day / outside hours / no slot)
    OUTSIDE_WINDOW = "outside_window"            # too soon (min notice) or too far ahead (horizon)
    SLOT_FULL = "slot_full"                      # all sales reps busy at that hour
    UNIT_TAKEN = "unit_taken"                    # another customer views this unit at that hour
    CUSTOMER_BUSY = "customer_busy"              # this customer already has a viewing at that hour
    DUPLICATE_UNIT = "duplicate_unit"            # this customer already has an upcoming viewing of this unit
    TOO_MANY_ACTIVE = "too_many_active"          # reached the max upcoming viewings
    UNIT_UNAVAILABLE = "unit_unavailable"        # sold / reserved: nothing to view


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class SlotView(_Frozen):
    starts_at: datetime                          # Cairo local time (what the customer sees)
    free_places: int


class BookingView(_Frozen):
    code: str                                    # "B-4K9Q2M" — what the customer keeps
    unit_code: str
    starts_at: datetime                          # Cairo local time
    status: BookingStatus


class BookingOutcome(_Frozen):
    result: BookingResult
    booking: BookingView | None = None           # the new booking, or the conflicting existing one
    replayed: bool = False                       # True = same request seen before; nothing new was written
    alternatives: tuple[SlotView, ...] = ()      # nearest free slots for this unit when the requested one failed

    @property
    def ok(self) -> bool:
        return self.result is BookingResult.BOOKED
