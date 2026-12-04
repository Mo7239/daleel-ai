"""Create the viewing slots for the next booking horizon, for EVERY project with a unit on the site (to buy, to rent
or land). Safe to run any time; adds only missing slots.

    python -m scripts.plan_slots            # default: BOOKING__HORIZON_DAYS
    python -m scripts.plan_slots --days 30
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import select

from daleel.core.clock import SystemClock
from daleel.core.config import get_settings
from daleel.core.logging import configure_logging
from daleel.db.models import Building, Phase, Project, Unit
from daleel.db.session import Database
from daleel.services.slots import SlotPlanner


async def main(days: int | None) -> int:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    try:
        async with db.session() as s:
            listed = (select(Phase.project_id).join(Building, Building.phase_id == Phase.id)
                      .join(Unit, Unit.building_id == Building.id).where(Unit.listed_at.is_not(None)))
            projects = (await s.execute(select(Project.id, Project.name_ar).where(Project.id.in_(listed))
                                        .order_by(Project.code))).all()
        if not projects:
            print("❌ مفيش مشروع فيه وحدات على الموقع — شغّل python -m scripts.seed الأول.")
            return 1
        planner = SlotPlanner(db, SystemClock(settings.app.tz), settings.booking)
        for project_id, name in projects:
            added = await planner.ensure(project_id, days)
            print(f"✅ {name}: اتضاف {added} ميعاد معاينة جديد.")
    finally:
        await db.dispose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=None)
    sys.exit(asyncio.run(main(parser.parse_args().days)))
