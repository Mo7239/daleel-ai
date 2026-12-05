"""Pin the demo projects on the map (batch T1): each project with no pin yet gets an approximate one from its city
(or its governorate's capital). Approximate on purpose — move the pin from the project's form afterwards.

    python -m scripts.set_demo_places
"""
from __future__ import annotations

import asyncio
import sys
from decimal import Decimal

from sqlalchemy import select

from daleel.core.config import get_settings
from daleel.core.logging import configure_logging
from daleel.db.models import Project
from daleel.db.session import Database
from daleel.domain.enums import Governorate

# the city names the team writes → a point in it
CITIES: dict[str, tuple[str, str]] = {
    "القاهرة الجديدة": ("30.007400", "31.491300"),     # التجمع الخامس
    "المنصورة الجديدة": ("31.476500", "31.501500"),
    "المنصورة": ("31.040900", "31.378500"),
    "طلخا": ("31.053900", "31.377900"),
    "الشيخ زايد": ("30.039500", "30.966700"),
    "6 أكتوبر": ("29.938200", "30.913800"),
    "العاصمة الإدارية": ("30.019800", "31.761000"),
}
CAPITALS: dict[Governorate, tuple[str, str]] = {
    Governorate.CAIRO: ("30.044400", "31.235700"), Governorate.GIZA: ("30.013100", "31.208900"),
    Governorate.ALEXANDRIA: ("31.200100", "29.918700"), Governorate.DAKAHLIA: ("31.040900", "31.378500"),
    Governorate.QALYUBIA: ("30.459700", "31.178600"), Governorate.SHARQIA: ("30.587700", "31.502000"),
    Governorate.GHARBIA: ("30.786500", "31.000400"), Governorate.KAFR_EL_SHEIKH: ("31.111700", "30.939900"),
    Governorate.DAMIETTA: ("31.416500", "31.813300"),
}


async def main() -> int:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    done = 0
    try:
        async with db.session() as s:
            for p in await s.scalars(select(Project).where(Project.lat.is_(None)).order_by(Project.code)):
                point = next((v for k, v in CITIES.items() if k in p.city_ar), None) or CAPITALS.get(p.governorate)
                if point is None:
                    print(f"  skip    {p.code} ({p.city_ar}) — حطه بإيدك من صفحة المشروع")
                    continue
                p.lat, p.lng = Decimal(point[0]), Decimal(point[1])
                done += 1
                print(f"  pinned  {p.code} · {p.name_ar} · {p.city_ar} → {point[0]}, {point[1]} (تقريبي)")
            await s.commit()
    finally:
        await db.dispose()
    print(f"\n✅ اتحط مكان {done} مشروع.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
