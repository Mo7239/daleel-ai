"""A sales rep's deadline runs on working hours: found by the agent eval — a ticket opened Friday 22:23 told the
customer "a rep will contact you by Saturday 2:23 at night"."""
from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from daleel.core.config import BookingSettings
from daleel.core.hours import SALES_CENTER, WorkingHours

CAIRO = ZoneInfo("Africa/Cairo")


def at(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=CAIRO)


@pytest.mark.parametrize(("start", "hours", "due"), [
    (at(11, 20, 22, 23), 4, at(11, 21, 14)),         # Friday night (closed) → Saturday 10:00 + 4 h
    (at(11, 21, 11), 2, at(11, 21, 13)),             # inside the day: plain addition
    (at(11, 21, 16, 30), 4, at(11, 22, 12, 30)),     # 1.5 h today, 2.5 h tomorrow
    (at(11, 19, 17), 2, at(11, 21, 11)),             # Thursday 17:00 → 1 h Thursday, skip Friday, 1 h Saturday
    (at(11, 22, 7), 2, at(11, 22, 12)),              # before opening → counts from 10:00
    (at(11, 22, 10), 8, at(11, 22, 18)),             # exactly one working day ends at closing time
    (at(11, 22, 10), 24, at(11, 24, 18)),            # 24 working hours = 3 working days
])
def test_sla_hours_count_only_while_the_center_is_open(start: datetime, hours: int, due: datetime) -> None:
    assert SALES_CENTER.add(start, hours, CAIRO) == due


def test_utc_input_is_read_in_cairo_time() -> None:
    friday_night = datetime(2026, 11, 20, 20, 23, tzinfo=UTC)                     # 22:23 Cairo
    assert SALES_CENTER.add(friday_night, 4, CAIRO) == at(11, 21, 14)


def test_the_hours_come_from_the_booking_settings() -> None:
    hours = WorkingHours.of(BookingSettings(open_hour=9, close_hour=17, closed_weekdays=[4, 5]))
    assert hours.add(at(11, 20, 12), 1, CAIRO) == at(11, 22, 10)                  # Fri + Sat closed → Sunday
    with pytest.raises(ValueError):
        hours.add(datetime(2026, 11, 20, 12), 1, CAIRO)                          # a naive datetime is a bug