"""Time as a dependency.

Booking, SLAs and follow-ups all depend on "now". Injecting a Clock (instead of calling datetime.now()) lets
tests freeze time ("it's Friday 23:18") and lets the follow-up simulator fast-forward days.
Rule: store UTC in the database, convert to the business timezone only for display / business-day logic.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Protocol, runtime_checkable
from zoneinfo import ZoneInfo


@runtime_checkable
class Clock(Protocol):
    @property
    def tz(self) -> ZoneInfo: ...

    def now_utc(self) -> datetime: ...

    def now_local(self) -> datetime: ...

    def today_local(self) -> date: ...


class _BaseClock:
    def __init__(self, tz: ZoneInfo) -> None:
        self._tz = tz

    @property
    def tz(self) -> ZoneInfo:
        return self._tz

    def now_utc(self) -> datetime:                         # pragma: no cover - overridden
        raise NotImplementedError

    def now_local(self) -> datetime:
        return self.now_utc().astimezone(self._tz)

    def today_local(self) -> date:
        return self.now_local().date()


class SystemClock(_BaseClock):
    """Real time."""

    def now_utc(self) -> datetime:
        return datetime.now(UTC)


class FixedClock(_BaseClock):
    """Frozen, controllable time for tests and the follow-up simulator."""

    def __init__(self, at: datetime, tz: ZoneInfo) -> None:
        if at.tzinfo is None:
            raise ValueError("FixedClock needs an aware datetime")
        super().__init__(tz)
        self._now = at.astimezone(UTC)

    def now_utc(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta

    def set(self, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("needs an aware datetime")
        self._now = at.astimezone(UTC)
