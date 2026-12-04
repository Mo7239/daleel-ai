"""Verification codes against a real Redis: delivery, single use, tries, cooldown, hourly limits, nothing in clear."""
from __future__ import annotations

from datetime import timedelta

import pytest
from redis.asyncio import Redis

from daleel.auth.codes import CodeExhausted, CodeRejected, VerificationCodes
from daleel.auth.contacts import Contact
from daleel.auth.keys import Keys
from daleel.auth.senders import CodePurpose, ContactNotSupported, Senders
from daleel.core.clock import FixedClock
from daleel.core.config import AuthSettings
from daleel.core.errors import DependencyUnavailable, RateLimited
from daleel.domain.enums import ContactKind
from tests.integration.auth.conftest import RecordingSender

SARA = Contact(ContactKind.EMAIL, "sara.mostafa@gmail.com")
PHONE = Contact(ContactKind.PHONE, "+201012345678")


def build(redis: Redis, keys: Keys, clock: FixedClock, ns: str, sender: RecordingSender | None = None,
          **settings: object) -> tuple[VerificationCodes, RecordingSender]:
    sender = sender or RecordingSender()
    codes = VerificationCodes(redis, keys, Senders({ContactKind.EMAIL: sender}, [ContactKind.EMAIL]),
                              AuthSettings(**settings), clock, namespace=ns)          # type: ignore[arg-type]
    return codes, sender


async def test_the_right_code_works_once(redis: Redis, keys: Keys, clock: FixedClock, namespace: str) -> None:
    codes, inbox = build(redis, keys, clock, namespace)
    sent = await codes.send(CodePurpose.SIGNUP, SARA, "41.33.12.7")
    assert (sent.to, sent.expires_in_s, sent.resend_after_s) == ("s***@gmail.com", 600, 60)
    code = inbox.last_code
    assert len(code) == 6 and code.isdigit()
    await codes.verify(CodePurpose.SIGNUP, SARA, code)
    with pytest.raises(CodeRejected):                                    # used up
        await codes.verify(CodePurpose.SIGNUP, SARA, code)


async def test_arabic_digits_are_accepted(redis: Redis, keys: Keys, clock: FixedClock, namespace: str) -> None:
    codes, inbox = build(redis, keys, clock, namespace)
    await codes.send(CodePurpose.SIGNUP, SARA, None)
    arabic = inbox.last_code.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    await codes.verify(CodePurpose.SIGNUP, SARA, f" {arabic} ")


async def test_a_code_is_bound_to_its_purpose(redis: Redis, keys: Keys, clock: FixedClock, namespace: str) -> None:
    codes, inbox = build(redis, keys, clock, namespace)
    await codes.send(CodePurpose.SIGNUP, SARA, None)
    with pytest.raises(CodeRejected):
        await codes.verify(CodePurpose.RESET, SARA, inbox.last_code)    # a signup code can't reset a password


async def test_wrong_tries_count_down_then_the_code_dies(redis: Redis, keys: Keys, clock: FixedClock,
                                                         namespace: str) -> None:
    codes, inbox = build(redis, keys, clock, namespace)
    await codes.send(CodePurpose.SIGNUP, SARA, None)
    right = inbox.last_code
    wrong = "000000" if right != "000000" else "111111"
    for left in (4, 3, 2, 1):
        with pytest.raises(CodeRejected) as err:
            await codes.verify(CodePurpose.SIGNUP, SARA, wrong)
        assert err.value.context["attempts_left"] == left
    with pytest.raises(CodeExhausted):
        await codes.verify(CodePurpose.SIGNUP, SARA, wrong)
    with pytest.raises(CodeRejected):                                    # even the right code is dead now
        await codes.verify(CodePurpose.SIGNUP, SARA, right)


async def test_resend_waits_then_replaces_the_old_code(redis: Redis, keys: Keys, clock: FixedClock,
                                                       namespace: str) -> None:
    codes, inbox = build(redis, keys, clock, namespace)
    await codes.send(CodePurpose.SIGNUP, SARA, None)
    first = inbox.last_code
    clock.advance(timedelta(seconds=40))
    with pytest.raises(RateLimited) as err:
        await codes.send(CodePurpose.SIGNUP, SARA, None)
    assert err.value.context["retry_after_s"] == 20
    clock.advance(timedelta(seconds=20))
    await codes.send(CodePurpose.SIGNUP, SARA, None)
    second = inbox.last_code
    if first != second:
        with pytest.raises(CodeRejected):                                # only the newest code is live
            await codes.verify(CodePurpose.SIGNUP, SARA, first)
    await codes.verify(CodePurpose.SIGNUP, SARA, second)


async def test_hourly_limits_per_contact_and_per_ip(redis: Redis, keys: Keys, clock: FixedClock,
                                                    namespace: str) -> None:
    codes, _ = build(redis, keys, clock, namespace, otp_per_destination_hourly=2, otp_per_ip_hourly=3)
    for _ in range(2):
        await codes.send(CodePurpose.SIGNUP, SARA, "41.33.12.7")
        clock.advance(timedelta(seconds=61))
    with pytest.raises(RateLimited):                                     # third code to Sara this hour
        await codes.send(CodePurpose.SIGNUP, SARA, "41.33.12.7")
    other = Contact(ContactKind.EMAIL, "karim@example.com")
    with pytest.raises(RateLimited) as err:                              # same IP, 4th request this hour
        await codes.send(CodePurpose.SIGNUP, other, "41.33.12.7")
    assert "جرّب تاني بعد" in err.value.message_ar
    await codes.send(CodePurpose.SIGNUP, other, "156.200.1.9")           # another IP is fine


async def test_a_kind_without_a_live_sender_is_refused(redis: Redis, keys: Keys, clock: FixedClock,
                                                      namespace: str) -> None:
    codes, inbox = build(redis, keys, clock, namespace)
    with pytest.raises(ContactNotSupported):
        await codes.send(CodePurpose.SIGNUP, PHONE, None)
    assert inbox.codes == []


async def test_a_failed_delivery_leaves_no_live_code(redis: Redis, keys: Keys, clock: FixedClock,
                                                     namespace: str) -> None:
    codes, _ = build(redis, keys, clock, namespace, sender=RecordingSender(fail=True))
    with pytest.raises(DependencyUnavailable):
        await codes.send(CodePurpose.SIGNUP, SARA, None)
    assert [k async for k in redis.scan_iter(f"{namespace}:code:*")] == []


async def test_redis_holds_no_email_and_no_code(redis: Redis, keys: Keys, clock: FixedClock, namespace: str) -> None:
    codes, inbox = build(redis, keys, clock, namespace)
    await codes.send(CodePurpose.SIGNUP, SARA, "41.33.12.7")
    dump = b""
    async for key in redis.scan_iter(f"{namespace}:*"):
        dump += key
        if await redis.type(key) == b"hash":
            dump += b"".join(v for kv in (await redis.hgetall(key)).items() for v in kv)
    assert b"sara" not in dump and b"41.33" not in dump and inbox.last_code.encode() not in dump