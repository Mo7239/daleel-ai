"""The ML lead score from the command line (batch L2): the same as the admin's page, for a terminal.

    python -m scripts.lead_score versions                 every trained version, its test numbers, which is active
    python -m scripts.lead_score activate ls-20261209-0440   use this version (only one that passed its test)
    python -m scripts.lead_score run                      score every active lead now, and show the hottest
    python -m scripts.lead_score show <customer id>       one customer's score, reasons and SHAP breakdown

The API also scores every hour by itself once a version is active (LEAD_SCORE__EVERY_MINUTES).
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid

from redis.asyncio import Redis

from daleel.core.clock import SystemClock
from daleel.core.config import get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.session import Database
from daleel.services.lead_score import LeadScoreDesk


def pct(v: float) -> str:
    return f"{v * 100:.1f}%"


async def main(command: str, arg: str | None) -> int:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    redis = Redis.from_url(settings.redis.url(settings.redis.cache_db))
    desk = LeadScoreDesk(db, SystemClock(settings.app.tz), settings.lead_score, redis)
    try:
        if command == "versions":
            page = await desk.page()
            if not page.versions:
                print(f"مفيش إصدارات في {desk.folder}: شغّل python -m scripts.train_lead_score الأول.")
            for v in page.versions:
                mark = "← المفعّل" if v.active else ("" if v.fit_to_use else "(ماينفعش يتفعّل)")
                nums = (f"الموديل ROC-AUC {v.model.roc_auc:.3f}، أعلى 10% بيمسك {pct(v.model.recall_top10)} | "
                        f"القاعدة {v.rule.roc_auc:.3f}، {pct(v.rule.recall_top10)}") if v.model and v.rule else ""
                print(f"{v.version}  {nums}  {mark}")
            print(f"آخر تقييم: {page.last_run or 'لسه'} — دلوقتي: {page.scored_now}")
        elif command == "activate":
            if not arg:
                print("اكتب اسم الإصدار: python -m scripts.lead_score activate ls-…")
                return 2
            out = await desk.activate(None, arg)
            print(f"اتفعّل {out.version}. التقييم بيشتغل لوحده كل {settings.lead_score.every_minutes} دقيقة، "
                  "أو شغّله دلوقتي: python -m scripts.lead_score run")
        elif command == "run":
            run = await desk.run()
            if run is None:
                print("مفيش إصدار مفعّل، أو التقييم شغال دلوقتي فعلاً.")
                return 1
            print(f"اتقيّم {run.scored} عميل بالإصدار {run.version} (اتسجل {run.written} تغيير): "
                  f"ساخن {run.bands['hot']}، دافي {run.bands['warm']}، بارد {run.bands['cold']}")
            for x in await desk.leads(limit=10):
                print(f"  {pct(x.probability):>6}  {x.band_ar:<5} {x.name} — {'، '.join(x.reasons_for) or '—'}")
        elif command == "show":
            if not arg:
                print("اكتب رقم العميل (customer id).")
                return 2
            story = await desk.customer(uuid.UUID(arg))
            for lead in story.leads:
                if lead.latest:
                    x = lead.latest
                    print(f"{x.name} ({x.project_code}): {pct(x.probability)} {x.band_ar}")
                    print(f"  ليه: {'، '.join(x.reasons_for) or '—'}")
                    print(f"  ضد: {'، '.join(x.reasons_against) or '—'}")
                if lead.explained:
                    e = lead.explained
                    print(f"  SHAP دلوقتي: النسبة {pct(e.probability)}، الأساس {e.bias:+.3f} → {e.raw_log_odds:+.3f}")
                    for f in e.features[:10]:
                        value = "مش معروف" if f.value is None else f"{f.value:g}"
                        print(f"    {f.contribution:+.3f}  {f.label_ar} = {value}")
        return 0
    except DaleelError as e:
        print(e.for_operator())
        return 1
    finally:
        await redis.aclose()
        await db.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["versions", "activate", "run", "show"])
    parser.add_argument("arg", nargs="?")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.command, args.arg)))
