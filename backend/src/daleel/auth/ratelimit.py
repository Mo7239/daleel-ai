"""Fixed-window counters in Redis: "at most N per window" for codes now, chat bursts later.

One INCR per hit, the window's expiry set on the first hit only (`EXPIRE ... NX`), both in one round trip. A fixed
window can let 2×N through at a window edge; for "stop SMS pumping / stop bots" that is fine and costs one key.
"""
from __future__ import annotations

from redis.asyncio import Redis

from daleel.core.errors import RateLimited


class FixedWindowLimiter:
    def __init__(self, redis: Redis, namespace: str) -> None:
        self._redis = redis
        self._ns = namespace

    async def hit(self, key: str, limit: int, window_s: int) -> int:
        """Count one hit. Returns how many are left; over the limit → RateLimited (with seconds to wait)."""
        name = f"{self._ns}:rl:{key}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(name)
            pipe.expire(name, window_s, nx=True)
            count, _ = await pipe.execute()
        if count > limit:
            wait = max(await self._redis.ttl(name), 1)
            raise RateLimited(f"طلبات كتير. جرّب تاني بعد {_human(wait)}.", retry_after_s=wait, key=key)
        return limit - int(count)


def _human(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} ثانية"
    minutes = -(-seconds // 60)                              # round up: never promise less than the truth
    return "دقيقة" if minutes == 1 else f"{minutes} دقيقة"