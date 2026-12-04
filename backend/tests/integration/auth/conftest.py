"""Fixtures for the accounts tests: a real Redis (the cache DB), each test in its own key namespace."""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from daleel.auth.contacts import Contact
from daleel.auth.keys import Keys
from daleel.auth.senders import CodePurpose, Notice
from daleel.core.clock import FixedClock
from daleel.core.config import get_settings

NOW = datetime(2026, 11, 21, 13, 0, tzinfo=UTC)
SECRET = "test-secret-" + "x" * 40


class RecordingSender:
    """A ContactSender that keeps what it 'sent' — the tests read the code from here, like a user from their inbox."""

    def __init__(self, fail: bool = False) -> None:
        self.codes: list[tuple[Contact, CodePurpose, str]] = []
        self.notices: list[tuple[Contact, Notice]] = []
        self.fail = fail

    async def send_code(self, to: Contact, purpose: CodePurpose, code: str, minutes_valid: int) -> None:
        if self.fail:
            raise ConnectionError("provider down")
        self.codes.append((to, purpose, code))

    async def send_notice(self, to: Contact, notice: Notice) -> None:
        self.notices.append((to, notice))

    @property
    def last_code(self) -> str:
        return self.codes[-1][2]


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    settings = get_settings().redis
    client = Redis.from_url(settings.url(settings.cache_db))
    try:
        await client.ping()
    except (RedisConnectionError, OSError):
        await client.aclose()
        pytest.skip("Redis is not running")
    yield client
    await client.aclose()


@pytest.fixture
async def namespace(redis: Redis) -> AsyncIterator[str]:
    ns = f"test-auth-{uuid.uuid4().hex[:8]}"
    yield ns
    async for key in redis.scan_iter(f"{ns}:*"):
        await redis.delete(key)


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(NOW, ZoneInfo("Africa/Cairo"))


@pytest.fixture
def keys() -> Keys:
    return Keys(SECRET)