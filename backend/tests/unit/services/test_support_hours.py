"""When the team answers in الدعم الفني: Saturday to Thursday, 9 AM to 6 PM Cairo time."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from daleel.core.clock import FixedClock
from daleel.core.config import SupportSettings
from daleel.services.support import SupportHours, first_name

CAIRO = ZoneInfo("Africa/Cairo")


@pytest.mark.parametrize(("at", "open_"), [
    (datetime(2026, 12, 5, 9, 0, tzinfo=CAIRO), True),      # Saturday 9:00
    (datetime(2026, 12, 3, 17, 59, tzinfo=CAIRO), True),    # Thursday 17:59
    (datetime(2026, 12, 3, 18, 0, tzinfo=CAIRO), False),    # Thursday 18:00
    (datetime(2026, 12, 1, 8, 59, tzinfo=CAIRO), False),    # Tuesday 8:59
    (datetime(2026, 12, 4, 12, 0, tzinfo=CAIRO), False),    # Friday
])
def test_open_now(at: datetime, open_: bool) -> None:
    assert SupportHours(SupportSettings(), FixedClock(at, CAIRO)).open_now() is open_


def test_the_label() -> None:
    hours = SupportHours(SupportSettings(), FixedClock(datetime(2026, 12, 1, tzinfo=CAIRO), CAIRO))
    assert hours.label() == "من السبت للخميس، من 9 الصبح لـ 6 المسا"
    every_day = SupportHours(SupportSettings(closed_weekdays=[], open_hour=10, close_hour=14),
                             FixedClock(datetime(2026, 12, 1, tzinfo=CAIRO), CAIRO))
    assert every_day.label() == "كل يوم، من 10 الصبح لـ 2 الضهر"


def test_first_name() -> None:
    assert first_name("نور حسن") == "نور" and first_name(None) == "الفريق" and first_name("  ") == "الفريق"
