"""Delete guests older than 7 days who never signed up (a visitor's one chat message, its lead and conversation).

    python -m scripts.purge_guests

Safe to run any time (a guest younger than 7 days, or one who signed up, is never touched). Run it daily in
production (a scheduled job); locally, whenever you like.
"""
from __future__ import annotations

import asyncio
import sys

from redis.asyncio import Redis

from daleel.auth.captcha import NoCaptcha
from daleel.core.clock import SystemClock
from daleel.core.config import get_settings
from daleel.core.logging import configure_logging
from daleel.db.session import Database
from daleel.services.guests import GUEST_DAYS, GuestPasses


async def main() -> int:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    redis = Redis.from_url(settings.redis.url(settings.redis.cache_db))
    try:
        count = await GuestPasses(db, redis, SystemClock(settings.app.tz), NoCaptcha()).purge()
    finally:
        await redis.aclose()
        await db.dispose()
    print(f"اتمسح {count} زائر أقدم من {GUEST_DAYS} أيام ومعملش حساب.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
