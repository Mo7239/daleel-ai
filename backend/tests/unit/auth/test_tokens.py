"""Tokens: round-trip, the two audiences never mix, expiry follows our clock, tampering is caught."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import jwt
import pytest
from pydantic import SecretStr

from daleel.auth.keys import Keys, same
from daleel.auth.tokens import AccessTokens, Audience, new_refresh_token, refresh_digest
from daleel.core.clock import FixedClock
from daleel.core.config import AuthSettings
from daleel.core.errors import Unauthorized
from daleel.domain.enums import SessionSubject, StaffRole

SECRET = "test-secret-" + "x" * 40
NOW = datetime(2026, 11, 21, 13, 0, tzinfo=UTC)


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(NOW, ZoneInfo("Africa/Cairo"))


@pytest.fixture
def tokens(clock: FixedClock) -> AccessTokens:
    return AccessTokens(AuthSettings(jwt_secret=SecretStr(SECRET)), clock)


def test_a_customer_token_round_trips(tokens: AccessTokens) -> None:
    cid, sid = uuid.uuid4(), uuid.uuid4()
    issued = tokens.issue(SessionSubject.CUSTOMER, cid, sid)
    claims = tokens.verify(issued.token, Audience.WEB)
    assert (claims.subject, claims.subject_id, claims.session_id, claims.role) == (
        SessionSubject.CUSTOMER, cid, sid, None)
    assert claims.expires_at == issued.expires_at == NOW + timedelta(minutes=15)


def test_the_two_sites_never_accept_each_others_tokens(tokens: AccessTokens) -> None:
    customer = tokens.issue(SessionSubject.CUSTOMER, uuid.uuid4(), uuid.uuid4()).token
    staff = tokens.issue(SessionSubject.STAFF, uuid.uuid4(), uuid.uuid4(), StaffRole.ADMIN).token
    assert tokens.verify(staff, Audience.STAFF).role is StaffRole.ADMIN
    with pytest.raises(Unauthorized):
        tokens.verify(customer, Audience.STAFF)
    with pytest.raises(Unauthorized):
        tokens.verify(staff, Audience.WEB)


def test_roles_belong_to_staff_only(tokens: AccessTokens) -> None:
    with pytest.raises(ValueError):
        tokens.issue(SessionSubject.STAFF, uuid.uuid4(), uuid.uuid4())
    with pytest.raises(ValueError):
        tokens.issue(SessionSubject.CUSTOMER, uuid.uuid4(), uuid.uuid4(), StaffRole.STAFF)


def test_expiry_follows_our_clock(tokens: AccessTokens, clock: FixedClock) -> None:
    token = tokens.issue(SessionSubject.CUSTOMER, uuid.uuid4(), uuid.uuid4()).token
    clock.advance(timedelta(minutes=14, seconds=59))
    tokens.verify(token, Audience.WEB)
    clock.advance(timedelta(seconds=1))
    with pytest.raises(Unauthorized) as err:
        tokens.verify(token, Audience.WEB)
    assert "خلصت" in err.value.message_ar


def test_tampering_and_foreign_keys_are_caught(tokens: AccessTokens) -> None:
    token = tokens.issue(SessionSubject.CUSTOMER, uuid.uuid4(), uuid.uuid4()).token
    payload = jwt.decode(token, options={"verify_signature": False})
    forged_role = jwt.encode({**payload, "typ": "staff", "aud": "daleel-staff", "role": "admin"}, "y" * 48)
    for bad in (token[:-2] + "xx", forged_role, "not-a-jwt"):
        with pytest.raises(Unauthorized):
            tokens.verify(bad, Audience.STAFF if bad is forged_role else Audience.WEB)


def test_a_short_secret_is_refused(clock: FixedClock) -> None:
    with pytest.raises(ValueError):
        AccessTokens(AuthSettings(jwt_secret=SecretStr("short")), clock)


def test_refresh_tokens_are_random_and_stored_as_a_digest() -> None:
    a, b = new_refresh_token(), new_refresh_token()
    assert a != b and len(a) == 43
    assert len(refresh_digest(a)) == 64 and refresh_digest(a) == refresh_digest(a) != refresh_digest(b)


def test_keyed_digests_differ_per_purpose_and_secret() -> None:
    keys = Keys(SECRET)
    otp = keys.digest("otp", "sara@gmail.com", "481516")
    assert otp == keys.digest("otp", "sara@gmail.com", "481516")
    assert otp != keys.digest("contact", "sara@gmail.com", "481516")          # another purpose
    assert otp != Keys("z" * 40).digest("otp", "sara@gmail.com", "481516")    # another server
    assert keys.digest("x", "ab", "c") != keys.digest("x", "a", "bc")          # parts can't slide
    assert same(otp, otp) and not same(otp, otp[:-1] + "0")
    with pytest.raises(ValueError):
        Keys("short")