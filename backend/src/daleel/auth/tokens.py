"""Access tokens (JWT, minutes) and refresh tokens (random, long-lived, stored only as a digest).

Access token: signed, short-lived, carries WHO (subject + id), the SESSION it belongs to, and for staff the ROLE.
The audience separates the two sites: a customer's token is refused by staff endpoints and vice versa.
Every request still checks the session is alive (sessions service), so logging out ends access at once.

Refresh token: 256 random bits. Unlike a password it can't be guessed, so a plain sha256 is enough to store it —
argon2's slowness buys nothing against a secret nobody can enumerate, and would slow every refresh.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt

from daleel.core.clock import Clock
from daleel.core.config import AuthSettings
from daleel.core.errors import Unauthorized
from daleel.domain.enums import SessionSubject, StaffRole

ISSUER = "daleel-api"


class Audience(StrEnum):
    WEB = "daleel-web"                  # the customer site
    STAFF = "daleel-staff"              # the staff / admin dashboards

    @classmethod
    def of(cls, subject: SessionSubject) -> Audience:
        return cls.WEB if subject is SessionSubject.CUSTOMER else cls.STAFF


@dataclass(frozen=True, slots=True)
class AccessClaims:
    """What a verified access token says. Endpoints read the caller from here — never from the request body."""
    subject: SessionSubject
    subject_id: uuid.UUID               # customer.id or staff.id
    session_id: uuid.UUID               # auth_session.id: checked alive on every request
    role: StaffRole | None              # staff only
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedAccess:
    token: str
    expires_at: datetime                # the frontend refreshes a little before this


class AccessTokens:
    def __init__(self, settings: AuthSettings, clock: Clock) -> None:
        self._secret = settings.jwt_secret.get_secret_value()
        if len(self._secret) < 32:
            raise ValueError("AUTH__JWT_SECRET must be at least 32 characters")
        self._algorithm = settings.jwt_algorithm
        self._ttl = timedelta(minutes=settings.access_token_minutes)
        self._clock = clock

    def issue(self, subject: SessionSubject, subject_id: uuid.UUID, session_id: uuid.UUID,
              role: StaffRole | None = None) -> IssuedAccess:
        if (subject is SessionSubject.STAFF) != (role is not None):
            raise ValueError("a staff token needs a role; a customer token must not have one")
        now = self._clock.now_utc()
        expires = (now + self._ttl).replace(microsecond=0)        # a JWT keeps whole seconds
        claims = {"iss": ISSUER, "aud": Audience.of(subject).value, "sub": str(subject_id), "sid": str(session_id),
                  "typ": subject.value, "iat": now, "exp": expires}
        if role is not None:
            claims["role"] = role.value
        return IssuedAccess(jwt.encode(claims, self._secret, algorithm=self._algorithm), expires)

    def verify(self, token: str, audience: Audience) -> AccessClaims:
        """Signature, issuer, audience, then expiry against OUR clock (tests freeze time). Raises Unauthorized."""
        try:
            claims = jwt.decode(token, self._secret, algorithms=[self._algorithm], audience=audience.value,
                                issuer=ISSUER, options={"require": ["exp", "iat", "sub", "sid", "aud", "iss"],
                                                        "verify_exp": False, "verify_iat": False})
            subject = SessionSubject(claims["typ"])
            role = StaffRole(claims["role"]) if "role" in claims else None
            parsed = AccessClaims(subject, uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"]), role,
                                  datetime.fromtimestamp(claims["exp"], tz=UTC))
        except (jwt.PyJWTError, KeyError, ValueError) as exc:
            raise Unauthorized(reason=f"bad access token: {type(exc).__name__}") from exc
        is_staff = parsed.subject is SessionSubject.STAFF
        if Audience.of(parsed.subject) is not audience or is_staff != (role is not None):
            raise Unauthorized(reason="token type does not match its audience")
        if self._clock.now_utc() >= parsed.expires_at:
            raise Unauthorized("الجلسة خلصت، ادخل تاني.", reason="access token expired")
        return parsed


def new_refresh_token() -> str:
    """43 URL-safe characters = 256 random bits. Shown to the browser once (in a cookie), never stored."""
    return secrets.token_urlsafe(32)


def refresh_digest(token: str) -> str:
    """What the database keeps (auth_refresh_token.token_hash)."""
    return hashlib.sha256(token.encode()).hexdigest()