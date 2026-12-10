"""Why the home page shows a customer the markets it shows (batch R4): their market mix, and every note behind it.

    python -m scripts.reco_why 01012345678          by the customer's mobile number
    python -m scripts.reco_why <customer id>        or by their id

Prints each market's share of their recent attention, what the home page therefore shows (and whether in full),
and the notes: what they did (opened, stayed on, saved, booked, Daleel showed / searched in the chat), on which
market, its weight before fading and how much is left of it today.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from daleel.api.container import build_container
from daleel.auth.contacts import normalize_phone
from daleel.core.config import get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.models import Customer
from daleel.services.recommender import age_days

MARKET_AR = {"sale": "تمليك", "rent": "إيجار", "land": "أراضي"}
WHAT_AR = {"view": "فتح الصفحة", "click": "فتح الكارت", "dwell": "مكوث", "favorite": "حفظ", "share": "مشاركة",
           "ask_daleel": "سأل دليل عنها", "liked in chat": "عجبته في الشات", "shown in chat": "دليل عرضها",
           "booked": "حجز معاينة", "searched in chat": "دليل بحث له"}


async def main(who: str) -> int:
    settings = get_settings()
    configure_logging(settings)
    c = build_container(settings)
    try:
        try:
            customer_id = uuid.UUID(who)
        except ValueError:
            phone = normalize_phone(who)
            async with c.db.session() as s:
                found = await s.scalar(select(Customer.id).where(Customer.phone_e164 == phone))
            if found is None:
                print(f"مفيش عميل بالرقم {phone}.")
                return 1
            customer_id = found
        out = await c.recommendations.interest(customer_id)
        half = settings.reco.market_half_life_days
        print(f"\nالعميل {customer_id}  (الوزن بيقل للنص كل {half:g} يوم، والـ market بيظهر من "
              f"{settings.reco.market_min_share:.0%})\n")
        if not out.shares:
            print("مفيش أي إشارة لسه: الـ home بيعرض كل الـ markets، التمليك الأول.")
        for market, share in sorted(out.shares.items(), key=lambda kv: -kv[1]):
            print(f"  {MARKET_AR[market.value]:<7} {share:6.1%}  {'█' * round(share * 30)}")
        print("\nالـ home بيعرض:", " ← ".join(f"{MARKET_AR[m.value]} ({'كامل' if full else 'صفين'})"
                                             for m, full in out.shown) or "ولا حاجة")
        now, here = datetime.now(UTC), settings.app.tz
        print(f"\nالإشارات ({len(out.notes)})، الأحدث الأول:")
        for n in out.notes[:60]:
            left = n.weight * 0.5 ** (age_days(n.at, now) / half)
            what = WHAT_AR.get(n.what, n.what)
            print(f"  {n.at.astimezone(here):%Y-%m-%d %H:%M}  {MARKET_AR[n.market.value]:<7} {what:<16}"
                  f" {n.unit_code or '':<8} وزن {n.weight:g} → فاضل {left:.2f}")
        if len(out.notes) > 60:
            print(f"  … و{len(out.notes) - 60} إشارة أقدم")
        return 0
    except DaleelError as e:
        print(e.for_operator())
        return 1
    finally:
        await c.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="why the home page shows a customer these markets")
    parser.add_argument("who", help="the customer's mobile number or id")
    sys.exit(asyncio.run(main(parser.parse_args().who)))
