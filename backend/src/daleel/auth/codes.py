"""Verification codes (OTP) in Redis: 6 digits, minutes to live, a few tries, single use.

One live code per (purpose, contact). Its key and its stored digest are HMACs (auth/keys.py), so Redis holds no
email, no phone and no code. Limits, cheapest first:
  resend cooldown   a new code for the same contact only after `otp_resend_seconds`
  per IP            `otp_per_ip_hourly` codes an hour (one machine can't pump SMS to many numbers)
  per contact       `otp_per_destination_hourly` codes an hour (nobody floods one inbox)
  per code          `otp_max_attempts` wrong tries, then the code dies; the right code works once

Same answer whether or not an account exists: `send` can deliver a NOTICE instead of the code ("you already have
an account") or deliver nothing at all (a reset for an unknown email) — every check, limit and stored row is the
same, so neither the response nor its timing nor the cooldown tells anyone which case it was.
A `scope` binds a code to one account too (a dashboard code for Sara can't verify the contact for anyone else).
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass

from redis.asyncio import Redis

from daleel.auth.contacts import Contact
from daleel.auth.keys import Keys, same
from daleel.auth.ratelimit import FixedWindowLimiter
from daleel.auth.senders import CodePurpose, Notice, Senders
from daleel.core.clock import Clock
from daleel.core.config import AuthSettings
from daleel.core.errors import DependencyUnavailable, RateLimited, ValidationFailed
from daleel.core.logging import get_logger

log = get_logger(__name__)

HOUR_S = 3600
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")   # Arabic-Indic + Persian


class CodeRejected(ValidationFailed):
    code = "code_invalid"
    default_message_ar = "الكود غلط أو خلص، اطلب كود جديد."


class CodeExhausted(CodeRejected):
    code = "code_exhausted"
    default_message_ar = "جرّبت كتير. اطلب كود جديد."


@dataclass(frozen=True, slots=True)
class CodeSent:
    """What the screen shows after a code goes out."""
    to: str                         # masked: "s***@gmail.com"
    expires_in_s: int
    resend_after_s: int


class VerificationCodes:
    def __init__(self, redis: Redis, keys: Keys, senders: Senders, settings: AuthSettings, clock: Clock,
                 namespace: str = "auth") -> None:
        self._redis = redis
        self._keys = keys
        self._senders = senders
        self._s = settings
        self._clock = clock
        self._ns = namespace
        self._limits = FixedWindowLimiter(redis, namespace)

    def _contact_id(self, to: Contact) -> str:
        return self._keys.digest("contact", to.kind.value, to.value)

    def _key(self, purpose: CodePurpose, to: Contact, scope: str) -> str:
        return f"{self._ns}:code:{purpose.value}:{self._keys.digest('code-key', scope, to.kind.value, to.value)}"

    def _digest(self, purpose: CodePurpose, to: Contact, scope: str, code: str) -> str:
        return self._keys.digest("code", purpose.value, scope, to.kind.value, to.value, code)

    async def send(self, purpose: CodePurpose, to: Contact, client_ip: str | None, *, scope: str = "",
                   instead: Notice | None = None, silent: bool = False) -> CodeSent:
        """Send a code (or, `instead`, a notice; or, `silent`, nothing) — identical in every observable way."""
        sender = self._senders.for_contact(to)                     # not a live kind → refused before any count
        key = self._key(purpose, to, scope)
        now = self._clock.now_utc().timestamp()
        sent_at = await self._redis.hget(key, "sent_at")
        if sent_at is not None:
            wait = int(self._s.otp_resend_seconds - (now - float(sent_at)))
            if wait > 0:
                raise RateLimited(f"استنى {wait} ثانية وبعدين اطلب كود تاني.", retry_after_s=wait)
        if client_ip:                                              # the IP first: every attempt from it counts
            await self._limits.hit(f"code:ip:{self._keys.digest('ip', client_ip)}", self._s.otp_per_ip_hourly, HOUR_S)
        await self._limits.hit(f"code:to:{self._contact_id(to)}", self._s.otp_per_destination_hourly, HOUR_S)

        code = f"{secrets.randbelow(10**6):06d}"
        ttl = self._s.otp_ttl_minutes * 60
        async with self._redis.pipeline(transaction=True) as pipe:   # replaces any older code for this contact
            pipe.delete(key)
            pipe.hset(key, mapping={"digest": self._digest(purpose, to, scope, code), "attempts": 0, "sent_at": now})
            pipe.expire(key, ttl)
            await pipe.execute()
        try:
            if instead is not None:
                await sender.send_notice(to, instead)               # the stored code is never sent: it can't match
            elif not silent:
                await sender.send_code(to, purpose, code, self._s.otp_ttl_minutes)
        except Exception as exc:                                    # a code nobody received must not stay valid
            await self._redis.delete(key)
            log.error("code_send_failed", kind=to.kind.value, purpose=purpose.value, error=type(exc).__name__)
            raise DependencyUnavailable("مقدرناش نبعت الكود دلوقتي، جرّب تاني كمان شوية.") from exc
        log.info("code_sent", kind=to.kind.value, purpose=purpose.value)
        return CodeSent(to.masked, ttl, self._s.otp_resend_seconds)

    async def verify(self, purpose: CodePurpose, to: Contact, typed: str, *, scope: str = "") -> None:
        """Returns quietly when right (and the code is used up). Raises CodeRejected / CodeExhausted otherwise."""
        key = self._key(purpose, to, scope)
        code = typed.strip().translate(_DIGITS)
        attempts = await self._redis.hincrby(key, "attempts", 1)
        stored = await self._redis.hget(key, "digest")
        if stored is None:                                          # no live code (expired, used, never sent)
            await self._redis.delete(key)                           # the hincrby just created an empty hash
            raise CodeRejected()
        if attempts > self._s.otp_max_attempts:
            await self._redis.delete(key)
            raise CodeExhausted()
        if len(code) == 6 and code.isdigit() and same(_text(stored), self._digest(purpose, to, scope, code)):
            if await self._redis.delete(key) == 0:                  # a parallel request used it first
                raise CodeRejected()
            return
        left = self._s.otp_max_attempts - attempts
        if left <= 0:
            await self._redis.delete(key)
            raise CodeExhausted("الكود غلط، ودي كانت آخر محاولة. اطلب كود جديد.")
        raise CodeRejected(f"الكود غلط. فاضل {left} {'محاولة' if left == 1 else 'محاولات'}.", attempts_left=left)


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value