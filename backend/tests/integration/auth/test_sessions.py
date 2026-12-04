"""Sessions on the real database: rotation, theft detection, the two-tabs grace, revocation that bites at once."""
from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from daleel.auth.sessions import RefreshRetry, Sessions
from daleel.auth.tokens import AccessTokens, Audience
from daleel.core.clock import FixedClock
from daleel.core.config import AuthSettings
from daleel.core.errors import Unauthorized
from daleel.db.models import AuthSession, Customer, Staff
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import RevokeReason, SessionSubject, StaffRole
from tests.integration.auth.conftest import NOW, SECRET

SETTINGS = AuthSettings(jwt_secret=SecretStr(SECRET))
UA = "Mozilla/5.0 (Windows NT 10.0) Chrome/131"


@pytest.fixture
def sessions(seeded_db: Database, clock: FixedClock) -> Sessions:
    return Sessions(seeded_db, AccessTokens(SETTINGS, clock), SETTINGS, clock)


async def a_customer(db: Database) -> uuid.UUID:
    async with UnitOfWork(db) as uow:
        c = Customer(full_name="سارة مصطفى", first_name="سارة", email="sara.mostafa@gmail.com",
                     email_verified_at=NOW, password_hash="x")
        uow.session.add(c)
        await uow.commit()
    return c.id


async def a_staff(db: Database, role: StaffRole = StaffRole.STAFF) -> uuid.UUID:
    async with UnitOfWork(db) as uow:
        s = Staff(full_name="نور الدين حسن", email=f"{uuid.uuid4().hex[:6]}@daleel.example", password_hash="x",
                  role=role)
        uow.session.add(s)
        await uow.commit()
    return s.id


async def test_open_then_every_request_checks_the_session(sessions: Sessions, seeded_db: Database) -> None:
    sara = await a_customer(seeded_db)
    opened = await sessions.open(SessionSubject.CUSTOMER, sara, None, UA, "41.33.12.7")
    who = await sessions.authenticate(opened.access.token, Audience.WEB)
    assert (who.subject_id, who.session_id, who.role) == (sara, opened.session_id, None)
    assert opened.refresh_expires_at == NOW + timedelta(days=14)
    await sessions.logout(opened.refresh_token)
    with pytest.raises(Unauthorized):                                   # the access token still looks valid ...
        await sessions.authenticate(opened.access.token, Audience.WEB)  # ... but its session is over


async def test_refresh_rotates_and_extends(sessions: Sessions, seeded_db: Database, clock: FixedClock) -> None:
    sara = await a_customer(seeded_db)
    first = await sessions.open(SessionSubject.CUSTOMER, sara, None, UA, None)
    clock.advance(timedelta(days=3))
    second = await sessions.refresh(first.refresh_token, Audience.WEB)
    assert second.session_id == first.session_id and second.refresh_token != first.refresh_token
    assert second.refresh_expires_at == NOW + timedelta(days=17)        # idle expiry pushed forward
    await sessions.authenticate(second.access.token, Audience.WEB)


async def test_two_tabs_refreshing_together_are_not_a_theft(sessions: Sessions, seeded_db: Database,
                                                            clock: FixedClock) -> None:
    sara = await a_customer(seeded_db)
    opened = await sessions.open(SessionSubject.CUSTOMER, sara, None, UA, None)
    results = await asyncio.gather(sessions.refresh(opened.refresh_token, Audience.WEB),
                                   sessions.refresh(opened.refresh_token, Audience.WEB), return_exceptions=True)
    assert sum(isinstance(r, RefreshRetry) for r in results) == 1     # one rotated, the other is told to retry
    winner = next(r for r in results if not isinstance(r, BaseException))
    await sessions.refresh(winner.refresh_token, Audience.WEB)          # the session is still fine


async def test_a_reused_token_kills_the_session(sessions: Sessions, seeded_db: Database, clock: FixedClock) -> None:
    sara = await a_customer(seeded_db)
    stolen = await sessions.open(SessionSubject.CUSTOMER, sara, None, UA, None)
    owner = await sessions.refresh(stolen.refresh_token, Audience.WEB)
    clock.advance(timedelta(minutes=5))                                 # well past the grace
    with pytest.raises(Unauthorized):
        await sessions.refresh(stolen.refresh_token, Audience.WEB)      # the thief uses the old copy
    with pytest.raises(Unauthorized):
        await sessions.refresh(owner.refresh_token, Audience.WEB)       # and the session is gone for everyone
    async with seeded_db.session() as s:
        assert await s.scalar(select(AuthSession.revoke_reason)) is RevokeReason.TOKEN_REUSE


async def test_idle_and_absolute_expiry(sessions: Sessions, seeded_db: Database, clock: FixedClock) -> None:
    sara = await a_customer(seeded_db)
    opened = await sessions.open(SessionSubject.CUSTOMER, sara, None, UA, None)
    clock.advance(timedelta(days=15))
    with pytest.raises(Unauthorized):                                   # unused for 15 days > 14
        await sessions.refresh(opened.refresh_token, Audience.WEB)
    clock.set(NOW)
    token = (await sessions.open(SessionSubject.CUSTOMER, sara, None, UA, None)).refresh_token
    for _ in range(6):                                                  # used every 13 days, up to day 78 ...
        clock.advance(timedelta(days=13))
        token = (await sessions.refresh(token, Audience.WEB)).refresh_token
    clock.advance(timedelta(days=13))                                   # ... day 91 > 90: no session lives forever
    with pytest.raises(Unauthorized):
        await sessions.refresh(token, Audience.WEB)


async def test_a_customer_cookie_never_refreshes_on_the_staff_site(sessions: Sessions, seeded_db: Database) -> None:
    sara = await a_customer(seeded_db)
    opened = await sessions.open(SessionSubject.CUSTOMER, sara, None, UA, None)
    with pytest.raises(Unauthorized):
        await sessions.refresh(opened.refresh_token, Audience.STAFF)


async def test_log_out_everywhere_but_here(sessions: Sessions, seeded_db: Database) -> None:
    sara = await a_customer(seeded_db)
    laptop = await sessions.open(SessionSubject.CUSTOMER, sara, None, UA, "41.33.12.7")
    phone = await sessions.open(SessionSubject.CUSTOMER, sara, None, "iPhone Safari", "156.200.1.9")
    who = await sessions.authenticate(laptop.access.token, Audience.WEB)
    devices = await sessions.active(who)
    assert len(devices) == 2 and sum(d.current for d in devices) == 1
    ended = await sessions.revoke_all(SessionSubject.CUSTOMER, sara, RevokeReason.LOGOUT_ALL, keep=laptop.session_id)
    assert ended == 1
    await sessions.authenticate(laptop.access.token, Audience.WEB)
    with pytest.raises(Unauthorized):
        await sessions.authenticate(phone.access.token, Audience.WEB)


async def test_staff_roles_come_from_the_database(sessions: Sessions, seeded_db: Database) -> None:
    nour = await a_staff(seeded_db)
    opened = await sessions.open(SessionSubject.STAFF, nour, StaffRole.STAFF, UA, None)
    async with UnitOfWork(seeded_db) as uow:
        (await uow.session.get(Staff, nour)).role = StaffRole.ADMIN          # type: ignore[union-attr]
        await uow.commit()
    assert (await sessions.authenticate(opened.access.token, Audience.STAFF)).role is StaffRole.ADMIN