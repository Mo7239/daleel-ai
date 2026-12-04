"""Smoke test: are MySQL, Redis 8 (AOF + JSON + Search) and Qdrant reachable with the settings from .env?

Run from backend/:   python -m scripts.check_infra
Exit code 0 = all good, 1 = something is down (the output says what and why).
"""
from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable

from qdrant_client import AsyncQdrantClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from daleel.agent.checkpoint import missing_redis_modules
from daleel.core.config import Settings, get_settings
from daleel.core.logging import configure_logging


async def check_mysql(s: Settings) -> str:
    engine = create_async_engine(s.db.url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            version = (await conn.execute(text("SELECT VERSION()"))).scalar_one()
            charset = (await conn.execute(text("SELECT @@character_set_database"))).scalar_one()
        if charset != "utf8mb4":
            raise RuntimeError(f"database charset is {charset}, expected utf8mb4 (Arabic would break)")
        return f"MySQL {version} · {charset}"
    finally:
        await engine.dispose()


async def check_redis(s: Settings) -> str:
    client = Redis.from_url(s.redis.url(s.redis.checkpoint_db))
    try:
        await client.ping()
        aof = (await client.config_get("appendonly")).get("appendonly")
        if aof != "yes":
            raise RuntimeError("AOF persistence is OFF — checkpoints would be lost on restart")
        missing = await missing_redis_modules(client)
        if missing:
            raise RuntimeError(f"Redis has no {' / '.join(missing)} — the agent memory needs the redis:8 image")
        version = (await client.info("server")).get("redis_version")
        return f"Redis {version} · AOF={aof} · JSON + Search"
    finally:
        await client.aclose()


async def check_qdrant(s: Settings) -> str:
    if s.vector.qdrant_path:                                   # embedded local mode: a folder, no server
        client = AsyncQdrantClient(path=s.vector.qdrant_path)
        where = f"local folder {s.vector.qdrant_path}"
    else:
        key = s.vector.qdrant_api_key.get_secret_value() if s.vector.qdrant_api_key else None
        client = AsyncQdrantClient(url=s.vector.qdrant_url, api_key=key or None)
        where = s.vector.qdrant_url
    try:
        collections = await client.get_collections()
        return f"Qdrant ({where}) · {len(collections.collections)} collections"
    finally:
        await client.close()


async def main() -> int:
    settings = get_settings()
    configure_logging(settings)
    checks: dict[str, Callable[[Settings], Awaitable[str]]] = {
        "mysql": check_mysql, "redis": check_redis, "qdrant": check_qdrant,
    }
    results = await asyncio.gather(*(fn(settings) for fn in checks.values()), return_exceptions=True)
    ok = True
    for name, res in zip(checks, results, strict=True):
        if isinstance(res, BaseException):
            ok = False
            print(f"❌ {name:<7} {type(res).__name__}: {res}")
        else:
            print(f"✅ {name:<7} {res}")
    print(f"\nenv={settings.app.env} · agent={settings.llm.agent_model} · summary={settings.llm.summary_model}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
