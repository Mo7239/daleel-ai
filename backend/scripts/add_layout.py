"""Add a unit layout ("نموذج") with its 3D tour to a project, or replace its ZIP — as the team's form does.

    python -m scripts.add_layout RRE A3.zip --code A3 --type apartment_3br --baths 2 --finishing fully_finished
    python -m scripts.add_layout DALEEL A3.zip --code A3 --type apartment_3br --baths 2 --finishing fully_finished
    python -m scripts.add_layout RRE A3.zip --code A3 --replace          # a new ZIP for the same layout

The ZIP: layout.json (the plan, from the 3D pipeline) + one 360° picture per indoor room named after the room
("master.jpg"). It goes through the same checks as the dashboard's upload (TourDesk), as the first admin. Every unit
of the project with that type, bathrooms and finishing shows the tour at once.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

from daleel.api.container import build_container
from daleel.core.config import get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.models import Staff
from daleel.domain.enums import Finishing, StaffRole, UnitTypeCode
from daleel.services.tours import LayoutMeta


async def main(a: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    container = build_container(settings)
    try:
        async with container.db.session() as s:
            admin = await s.scalar(select(Staff.id).where(Staff.role == StaffRole.ADMIN, Staff.disabled_at.is_(None),
                                                          Staff.deleted_at.is_(None)).order_by(Staff.created_at))
        if admin is None:
            print("❌ مفيش أدمن — اعمل واحد بـ python -m scripts.create_admin الأول.")
            return 1
        data = await asyncio.to_thread(Path(a.zip).read_bytes)
        if a.replace:
            row = await container.tours.replace(admin, a.project, a.code, data)
        else:
            meta = LayoutMeta(code=a.code, name=a.name, unit_type_code=UnitTypeCode(a.type), bathrooms=a.baths,
                              finishing=Finishing(a.finishing))
            row = await container.tours.upload(admin, a.project, meta, data)
    except DaleelError as exc:
        print(f"❌ {exc.message_ar}")
        return 1
    finally:
        await container.close()
    print(f"✅ {row.code} · {row.name} · {row.rooms} أوض 360 · {row.walk_points} نقطة مشي · "
          f"بيظهر في {row.units} وحدة (نسخة {row.version}).")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project", help="the project's code (DALEEL, RRE …)")
    parser.add_argument("zip", help="the layout's ZIP")
    parser.add_argument("--code", required=True, help="the layout's code, e.g. A3")
    parser.add_argument("--name", default=None, help="its Arabic name (default: layout.json's)")
    parser.add_argument("--type", default="apartment_3br", choices=[t.value for t in UnitTypeCode
                                                                   if t is not UnitTypeCode.LAND_PLOT])
    parser.add_argument("--baths", type=int, default=2)
    parser.add_argument("--finishing", default="fully_finished", choices=[f.value for f in Finishing])
    parser.add_argument("--replace", action="store_true", help="a new ZIP for an existing layout")
    sys.exit(asyncio.run(main(parser.parse_args())))
