"""Signups waiting for their code — kept in Redis, never in the customer table.

A customer row exists only after the code is confirmed, so an unconfirmed signup can't hold an email or a phone
hostage. One pending signup per verified contact: a newer signup with the same email replaces the older one, and
since the code goes to that email, only its real owner can ever finish. Unfinished ones vanish after
`signup_ttl_minutes` — nothing to clean up.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict
from redis.asyncio import Redis

from daleel.auth.contacts import Contact
from daleel.auth.keys import Keys
from daleel.core.config import AuthSettings
from daleel.domain.enums import ContactKind, NotifyChannel


class PendingSignup(BaseModel):
    """Everything the account will be created with. The password is already an argon2 hash."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    full_name: str
    first_name: str
    verify_kind: ContactKind                # the contact the code was sent to (becomes verified)
    email: str | None                       # normalized
    phone: str | None                       # normalized E.164; stays unverified unless it is the verify contact
    password_hash: str
    notify_channel: NotifyChannel
    marketing_opt_in: bool                  # offers on the notify channel (unchecked by default on the form)
    requested_at: datetime

    @property
    def verify_contact(self) -> Contact:
        value = self.email if self.verify_kind is ContactKind.EMAIL else self.phone
        if value is None:
            raise ValueError("the verify contact is missing")
        return Contact(self.verify_kind, value)


class PendingSignups:
    def __init__(self, redis: Redis, keys: Keys, settings: AuthSettings, namespace: str = "auth") -> None:
        self._redis = redis
        self._keys = keys
        self._ttl = settings.signup_ttl_minutes * 60
        self._ns = namespace

    def _key(self, to: Contact) -> str:
        return f"{self._ns}:signup:{self._keys.digest('contact', to.kind.value, to.value)}"

    async def put(self, signup: PendingSignup) -> None:
        """Store (or replace) the signup for its verify contact, for `signup_ttl_minutes`."""
        await self._redis.set(self._key(signup.verify_contact), signup.model_dump_json(), ex=self._ttl)

    async def take(self, to: Contact) -> PendingSignup | None:
        """Read and delete in one step: a confirmed signup can only create one account."""
        raw = await self._redis.getdel(self._key(to))
        return None if raw is None else PendingSignup.model_validate_json(raw)

    async def exists(self, to: Contact) -> bool:
        return bool(await self._redis.exists(self._key(to)))