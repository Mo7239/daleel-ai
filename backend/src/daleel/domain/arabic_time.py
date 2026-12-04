"""How the site says a day and an hour in Arabic — ONE place: the booking calendar, the confirmation email and the
unit page all write "السبت 5 ديسمبر الساعة 1 الضهر" the same way. Input times are Cairo local."""
from __future__ import annotations

from datetime import date, datetime

WEEKDAYS = ("الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")      # Python weekday(): Monday=0
MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر",
          "ديسمبر")


def day_label(day: date) -> str:
    """date(2026, 12, 5) → "السبت 5 ديسمبر"."""
    return f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]}"


def hour_label(local: datetime) -> str:
    """13:00 → "1 الضهر", 10:00 → "10 الصبح", 16:30 → "4:30 العصر" (12-hour, the way people say it in Egypt)."""
    hour = local.hour % 12 or 12
    part = ("الصبح" if local.hour < 12 else "الضهر" if local.hour < 15 else "العصر" if local.hour < 18
            else "المسا")
    minutes = f":{local.minute:02d}" if local.minute else ""
    return f"{hour}{minutes} {part}"


def when_label(local: datetime) -> str:
    """→ "السبت 5 ديسمبر الساعة 1 الضهر"."""
    return f"{day_label(local.date())} الساعة {hour_label(local)}"
