"""Working hours of the sales center — the clock a sales rep's deadline runs on.

A ticket opened on Friday night (the center is closed on Fridays) must not promise "a rep will contact you by
2:23 at night": its SLA hours count only while the center is open (Saturday-Thursday, 10:00-18:00 Cairo), so a
4-hour ticket opened Friday 22:23 is due Saturday 14:00. Same hours as the viewings (BookingSettings).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from daleel.core.config import BookingSettings


@dataclass(frozen=True, slots=True)
class WorkingHours:
    """When the sales center works (Cairo local time)."""
    open_hour: int                      # 10 → 10:00
    close_hour: int                     # 18 → 18:00
    closed_weekdays: frozenset[int]     # Python weekday(): Monday=0 … Friday=4

    @classmethod
    def of(cls, booking: BookingSettings) -> WorkingHours:
        return cls(booking.open_hour, booking.close_hour, frozenset(booking.closed_weekdays))

    def add(self, start: datetime, hours: float, tz: ZoneInfo) -> datetime:
        """`start` + `hours` of working time, as an aware datetime in `tz`."""
        if start.tzinfo is None:
            raise ValueError("start must be timezone-aware")
        cursor, left = start.astimezone(tz), timedelta(hours=hours)
        for _ in range(370):                                   # a year of days: never loops forever
            day = cursor.date()
            opens = datetime.combine(day, time(self.open_hour), tzinfo=tz)
            closes = datetime.combine(day, time(0), tzinfo=tz) + timedelta(hours=self.close_hour)
            if day.weekday() in self.closed_weekdays or cursor >= closes:
                cursor = datetime.combine(day + timedelta(days=1), time(self.open_hour), tzinfo=tz)
                continue
            cursor = max(cursor, opens)
            if cursor + left <= closes:
                return cursor + left
            left -= closes - cursor
            cursor = datetime.combine(day + timedelta(days=1), time(self.open_hour), tzinfo=tz)
        raise ValueError("no working hours found within a year")


SALES_CENTER = WorkingHours.of(BookingSettings())