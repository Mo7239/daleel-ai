"""Train the ML lead score on a simulated market built on the real price list (batch L1).

    python -m scripts.train_lead_score                                12,000 customers, 270 days, seed 7
    python -m scripts.train_lead_score --customers 20000 --seed 11
    python -m scripts.train_lead_score --demo-shelf                   a made-up price list (no database needed)

It builds the market (src/daleel/ml/lead_score/simulate.py), takes weekly snapshots, trains and tests the model by
time, and writes a new version folder under LEAD_SCORE__MODELS_DIR (default backend/models/lead_score/<version>/):
the model, its calibration, its facts and report.md — the report is printed too. Nothing in the database changes;
using a version on the site comes in batch L2. The same seed always gives the same market and the same model.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

from daleel.core.config import get_settings
from daleel.core.logging import configure_logging
from daleel.db.session import Database
from daleel.ml.lead_score.model import Bands
from daleel.ml.lead_score.simulate import Simulator, demo_units
from daleel.ml.lead_score.sources import sale_price_list
from daleel.ml.lead_score.train import train


async def price_list() -> list[tuple[str, str, int]]:
    settings = get_settings()
    db = Database(settings.db)
    try:
        return await sale_price_list(db)
    finally:
        await db.dispose()


def main(customers: int, days: int, seed: int, demo: bool) -> int:
    settings = get_settings()
    configure_logging(settings)
    cfg = settings.lead_score
    units = demo_units() if demo else asyncio.run(price_list())
    if len(units) < 20:
        print("قايمة الأسعار فيها أقل من 20 وحدة بسعر معتمد: اعتمد الأسعار الأول، أو شغّله بـ --demo-shelf.")
        return 1
    print(f"السوق المحاكى: {customers:,} عميل على {days} يوم، على {len(units)} وحدة "
          f"({'قايمة تجريبية' if demo else 'قايمة الأسعار المعتمدة'}) × 3 مراحل، seed {seed}…", flush=True)
    started = time.monotonic()
    market = Simulator(units, seed=seed).run(customers=customers, days=days)
    print(f"  اتعمل في {time.monotonic() - started:.0f} ثانية: {len(market.leads):,} عميل، "
          f"{sum(1 for x in market.leads if x.purchases):,} اشتروا. بندرّب…", flush=True)
    bands = Bands(cfg.hot_share, cfg.hot_min_probability, cfg.warm_share, cfg.warm_min_probability)
    result = train(market, horizon_days=cfg.horizon_days, active_days=cfg.active_days, bands=bands,
                   seed_note=f"seed {seed}")
    folder = result.model.save(Path(cfg.models_dir) / result.model.version, result.report_md)
    print(f"  خلص في {time.monotonic() - started:.0f} ثانية.\n")
    print(result.report_md)
    print(f"الإصدار اتحفظ في: {folder}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--customers", type=int, default=12000)
    parser.add_argument("--days", type=int, default=270)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--demo-shelf", action="store_true", help="a made-up price list: no database needed")
    args = parser.parse_args()
    if not 1000 <= args.customers <= 60000 or not 240 <= args.days <= 540:
        parser.error("--customers 1000..60000, --days 240..540 (the split needs 6 months + a month + a test)")
    sys.exit(main(args.customers, args.days, args.seed, args.demo_shelf))
