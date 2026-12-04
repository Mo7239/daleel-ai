"""Load the master facts into the database (run AFTER `alembic upgrade head`).

    python -m scripts.seed                      # uses APP__DATA_DIR/master
    python -m scripts.seed --dir D:/other/master
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from daleel.core.config import get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.session import Database
from daleel.seed.catalog_seeder import CatalogSeeder
from daleel.seed.sources import MasterData


async def main(directory: Path) -> int:
    settings = get_settings()
    configure_logging(settings)
    try:
        data = MasterData.from_dir(directory)
    except DaleelError as exc:
        print(f"❌ {exc.message_ar}")
        return 1
    db = Database(settings.db)
    try:
        report = await CatalogSeeder(db, data).run()
    finally:
        await db.dispose()
    if report.already_seeded:
        print("ℹ️  الداتابيز فيها المشروع بالفعل — مفيش حاجة اتضافت.")
    else:
        counts = ", ".join(f"{k}={v}" for k, v in report.counts.items())
        print(f"✅ seeded (data v{data.facts.data_version}): {counts}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=None, help="folder with master_facts.json + units.csv")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.dir or get_settings().app.data_dir / "master")))
