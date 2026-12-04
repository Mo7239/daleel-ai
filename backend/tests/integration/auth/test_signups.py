"""Pending signups: replaced by a newer one for the same contact, taken exactly once, gone after their time."""
from __future__ import annotations

import asyncio

from redis.asyncio import Redis

from daleel.auth.contacts import Contact
from daleel.auth.keys import Keys
from daleel.auth.signups import PendingSignup, PendingSignups
from daleel.core.config import AuthSettings
from daleel.domain.enums import ContactKind, NotifyChannel
from tests.integration.auth.conftest import NOW

SARA = Contact(ContactKind.EMAIL, "sara.mostafa@gmail.com")


def signup(name: str) -> PendingSignup:
    return PendingSignup(full_name=name, first_name=name.split()[0], verify_kind=ContactKind.EMAIL,
                         email=SARA.value, phone=None, password_hash="$argon2id$fake",
                         notify_channel=NotifyChannel.EMAIL, marketing_opt_in=False, requested_at=NOW)


async def test_a_newer_signup_replaces_the_older_and_is_taken_once(redis: Redis, keys: Keys, namespace: str) -> None:
    store = PendingSignups(redis, keys, AuthSettings(), namespace=namespace)
    await store.put(signup("حد تاني"))                  # someone typed Sara's email first
    await store.put(signup("سارة مصطفى"))               # the real Sara signs up: hers wins
    assert await store.exists(SARA)
    first, second = await asyncio.gather(store.take(SARA), store.take(SARA))
    taken = [s for s in (first, second) if s is not None]
    assert [s.full_name for s in taken] == ["سارة مصطفى"]   # one account, never two
    assert not await store.exists(SARA)


async def test_it_expires(redis: Redis, keys: Keys, namespace: str) -> None:
    store = PendingSignups(redis, keys, AuthSettings(), namespace=namespace)
    await store.put(signup("سارة مصطفى"))
    ttl = await redis.ttl(next(iter([k async for k in redis.scan_iter(f"{namespace}:signup:*")])))
    assert 1790 <= ttl <= 1800                           # 30 minutes