"""The booking calendar's small pure pieces (batch 3-c): Arabic days and hours, a day's state, the email."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from daleel.auth.email_templates import BookingFacts, booking_email
from daleel.domain.arabic_time import day_label, hour_label, when_label
from daleel.services.viewings import CalendarSlot, DayState, SlotState, _day_state

CAIRO = ZoneInfo("Africa/Cairo")


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 5, hour, minute, tzinfo=CAIRO)


def test_days_and_hours_the_way_people_say_them() -> None:
    assert day_label(date(2026, 12, 5)) == "السبت 5 ديسمبر"
    assert day_label(date(2026, 12, 11)) == "الجمعة 11 ديسمبر"
    assert [hour_label(at(h)) for h in (10, 11, 12, 13, 14, 15, 17, 18)] == [
        "10 الصبح", "11 الصبح", "12 الضهر", "1 الضهر", "2 الضهر", "3 العصر", "5 العصر", "6 المسا"]
    assert hour_label(at(16, 30)) == "4:30 العصر"
    assert when_label(at(13)) == "السبت 5 ديسمبر الساعة 1 الضهر"


def slots(*states: SlotState) -> list[CalendarSlot]:
    return [CalendarSlot(starts_at=at(10 + i), label_ar="", state=s, reason_ar=None) for i, s in enumerate(states)]


def test_a_day_state_comes_from_its_slots() -> None:
    free, full, soon = SlotState.FREE, SlotState.FULL, SlotState.TOO_SOON
    assert _day_state([], 0) is DayState.CLOSED                                  # Friday: no slots at all
    assert _day_state(slots(soon, soon, soon), 0) is DayState.PAST                         # today, too late
    assert _day_state(slots(full, full, SlotState.UNIT_TAKEN), 0) is DayState.FULL
    assert _day_state(slots(free, free, full, full), 2) is DayState.FEW                       # 2 left: the yellow dot
    assert _day_state(slots(free, free, free, full), 3) is DayState.OPEN


def test_the_confirmation_email_says_what_when_where() -> None:
    facts = BookingFacts(booking_code="B-4K9Q2M", unit_code="A-019", unit_title="شقة 3 غرف بجنينة",
                         when_ar="السبت 5 ديسمبر الساعة 1 الضهر", place_ar="مركز مبيعات دليل، التجمع الخامس",
                         minutes=60)
    email = booking_email(facts, "http://localhost:5173")
    assert email.subject == "معاينتك اتأكدت: السبت 5 ديسمبر الساعة 1 الضهر (B-4K9Q2M)"
    for part in ("A-019", "B-4K9Q2M", "حوالي 60 دقيقة", "مركز مبيعات دليل", "http://localhost:5173/units/A-019"):
        assert part in email.text and part in email.html
    assert 'dir="rtl"' in email.html
