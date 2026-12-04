"""Conversation memory: the LangGraph checkpoint of each conversation in Redis 8 (thread_id = conversation id).

Why the SHALLOW saver, and why we delete writes (measured over 40 turns, see the design notes):
  * the default saver keeps EVERY checkpoint (one per graph step) → 16 MB per conversation after 40 turns;
  * the shallow saver keeps only the latest checkpoint, but on purpose leaves each step's "writes" behind
    (it needs them for `interrupt()`, which we don't use: write confirmation lives in the state);
  * shallow + pruned messages + deleting the writes of a FINISHED turn → a flat ~19 KB, however long the day.

Redis 8 ships JSON and Search; the saver needs both, so a Redis without them is refused at startup. Search
indexes only work in DB 0 (enforced in RedisSettings). Keys expire after `checkpoint_ttl_days` without activity.
This memory is a convenience, never the source of truth: the transcript, preferences, shown units and tickets
live in MySQL.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Protocol

from langgraph.checkpoint.redis.ashallow import AsyncShallowRedisSaver
from langgraph.checkpoint.redis.util import to_storage_safe_str
from redis.asyncio import Redis

from daleel.core.config import RedisSettings
from daleel.core.errors import ConfigurationError
from daleel.core.logging import get_logger

log = get_logger(__name__)

REQUIRED_MODULES: Mapping[str, str] = {"ReJSON": "JSON", "search": "Search"}     # MODULE LIST name → feature


class _ModuleLister(Protocol):
    def module_list(self) -> Awaitable[Any]: ...


async def missing_redis_modules(client: _ModuleLister) -> list[str]:
    """Features the checkpointer needs that this Redis lacks ([] = ready). Works with and without decoded replies."""
    loaded = set()
    for module in await client.module_list():
        name = module.get("name", module.get(b"name", b""))
        loaded.add(name.decode() if isinstance(name, bytes) else str(name))
    return [feature for name, feature in REQUIRED_MODULES.items() if name not in loaded]


@dataclass(frozen=True, slots=True)
class ConversationMemory:
    """The checkpointer for the graph + the Redis client the turn runner uses (locks, cleanup)."""
    saver: AsyncShallowRedisSaver
    redis: Redis

    async def drop_finished_writes(self, thread_id: str) -> int:
        """After a turn FINISHED, its step writes are never read again → delete them. Returns how many."""
        index = f"write_keys_zset:{thread_id}:{to_storage_safe_str('')}:shallow"
        keys = await self.redis.zrange(index, 0, -1)
        if keys:
            await self.redis.delete(*keys, index)
        return len(keys)

    async def forget(self, thread_id: str) -> None:
        """Delete a conversation's memory entirely (e.g. the customer's data was deleted)."""
        await self.saver.adelete_thread(thread_id)


@asynccontextmanager
async def open_memory(settings: RedisSettings) -> AsyncIterator[ConversationMemory]:
    """One per process: checks Redis has JSON + Search, creates the indexes, yields the memory."""
    client = Redis.from_url(settings.url(settings.checkpoint_db))     # ours: checked first, closed by us
    try:
        missing = await missing_redis_modules(client)
        if missing:
            raise ConfigurationError(reason=f"Redis has no {' / '.join(missing)}: run the redis:8 image",
                                     missing=missing)
        ttl = {"default_ttl": settings.checkpoint_ttl_days * 24 * 60, "refresh_on_read": True}     # minutes
        async with AsyncShallowRedisSaver.from_conn_string(redis_client=client, ttl=ttl) as saver:  # creates indexes
            log.info("memory_ready", db=settings.checkpoint_db, ttl_days=settings.checkpoint_ttl_days)
            yield ConversationMemory(saver=saver, redis=client)
    finally:
        await client.aclose()
