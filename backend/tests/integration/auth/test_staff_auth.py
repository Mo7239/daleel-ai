"""Staff sign-in: one answer for every failure, the lockout under parallel guesses, first-login change, disable."""
from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import pytest
from argon2 import PasswordHasher
from pydantic import SecretStr

from daleel.auth.lockout import AccountLocked, BadCredentials
from daleel.auth.passwords import Passwords, WeakPassword
from daleel.auth.sessions import Sessions
from daleel.auth.staff import StaffAuth
from daleel.auth.tokens import AccessTokens, Audience
from daleel.core.clock import FixedClock
from daleel.core.config import AuthSettings
from daleel.core.errors import Conflict, Unauthorized
from daleel.db.models import Staff
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import StaffRole
from tests.integration.auth.conftest import SECRET

SETTINGS = AuthSettings(jwt_secret=SecretStr(SECRET))
PASSWORDS = Passwords(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
UA = "Chrome on Windows"


@pytest.fixture
def auth(seeded_db: Database, clock: FixedClock) -> tuple[StaffAuth, Sessions]:
    sessions = Sessions(seeded_db, AccessTokens(SETTINGS, clock), SETTINGS, clock)
    return StaffAuth(seeded_db, PASSWORDS, sessions, SETTINGS, clock), sessions


async def nour(db: Database, password: str = "Temp1234", must_change: bool = True) -> uuid.UUID:
    async with UnitOfWork(db) as uow:
        s = Staff(full_name="نور الدين حسن", phone="+201012345678", password_hash=PASSWORDS.hash(password),
                  role=StaffRole.STAFF, must_change_password=must_change)
        uow.session.add(s)
        await uow.commit()
    return s.id


async def test_sign_in_with_a_temporary_password(auth: tuple[StaffAuth, Sessions], seeded_db: Database) -> None:
    staff_auth, sessions = auth
    await nour(seeded_db)
    done = await staff_auth.sign_in(" 0101 234 5678 ", "Temp1234", UA, "41.33.12.7")
    assert (done.role, done.must_change_password, done.first_name) == (StaffRole.STAFF, True, "نور")
    who = await sessions.authenticate(done.session.access.token, Audience.STAFF)
    assert who.must_change_password


@pytest.mark.parametrize(("phone", "password"), [("01012345678", "Wrong123"),
                                                 ("01099999999", "Temp1234"), ("not-a-number", "Temp1234")])
async def test_every_failure_looks_the_same(auth: tuple[StaffAuth, Sessions], seeded_db: Database, phone: str,
                                            password: str) -> None:
    await nour(seeded_db)
    with pytest.raises(BadCredentials) as err:
        await auth[0].sign_in(phone, password, UA, None)
    assert err.value.message_ar == "بيانات الدخول غلط."


async def test_parallel_guesses_still_lock_after_five(auth: tuple[StaffAuth, Sessions], seeded_db: Database,
                                                      clock: FixedClock) -> None:
    staff_auth, _ = auth
    await nour(seeded_db)
    results = await asyncio.gather(*(staff_auth.sign_in("01012345678", f"Wrong{i}x", UA, None)
                                     for i in range(5)), return_exceptions=True)
    assert all(isinstance(r, BadCredentials) for r in results)
    with pytest.raises(AccountLocked) as err:                         # even the RIGHT password, while locked
        await staff_auth.sign_in("01012345678", "Temp1234", UA, None)
    assert err.value.context["retry_after_s"] == 15 * 60
    clock.advance(timedelta(minutes=15))
    await staff_auth.sign_in("01012345678", "Temp1234", UA, None)


async def test_changing_the_password_ends_the_other_sessions(auth: tuple[StaffAuth, Sessions],
                                                             seeded_db: Database) -> None:
    staff_auth, sessions = auth
    await nour(seeded_db)
    laptop = await staff_auth.sign_in("01012345678", "Temp1234", UA, None)
    tablet = await staff_auth.sign_in("01012345678", "Temp1234", "iPad", None)
    who = await sessions.authenticate(laptop.session.access.token, Audience.STAFF)
    with pytest.raises(WeakPassword):
        await staff_auth.change_password(who, "Temp1234", "Temp1234")
    with pytest.raises(BadCredentials):
        await staff_auth.change_password(who, "Wrong123", "Nour2026x")
    await staff_auth.change_password(who, "Temp1234", "Nour2026x")
    assert not (await sessions.authenticate(laptop.session.access.token, Audience.STAFF)).must_change_password
    with pytest.raises(Unauthorized):
        await sessions.authenticate(tablet.session.access.token, Audience.STAFF)
    await staff_auth.sign_in("01012345678", "Nour2026x", UA, None)


async def test_disabling_locks_out_at_once(auth: tuple[StaffAuth, Sessions], seeded_db: Database) -> None:
    staff_auth, sessions = auth
    staff_id = await nour(seeded_db, must_change=False)
    done = await staff_auth.sign_in("01012345678", "Temp1234", UA, None)
    assert await staff_auth.disable(staff_id) == 1
    with pytest.raises(Unauthorized):
        await sessions.authenticate(done.session.access.token, Audience.STAFF)
    with pytest.raises(Unauthorized):
        await sessions.refresh(done.session.refresh_token, Audience.STAFF)
    with pytest.raises(BadCredentials):
        await staff_auth.sign_in("01012345678", "Temp1234", UA, None)


async def test_an_admin_creates_staff_with_a_temporary_password(auth: tuple[StaffAuth, Sessions],
                                                                seeded_db: Database) -> None:
    staff_auth, _ = auth
    admin_id, none = await staff_auth.create("محمد واصف", "01000000001", StaffRole.ADMIN, created_by=None,
                                             password="Admin2026x")
    assert none is None                                                 # chose their own: nothing to hand over
    hiba_id, temporary = await staff_auth.create(" هبة   علي ", "+20 111 222 3333", StaffRole.STAFF,
                                                 created_by=admin_id)
    assert temporary is not None and len(temporary) == 12
    done = await staff_auth.sign_in("01112223333", temporary, UA, None)
    assert done.must_change_password and done.first_name == "هبة"
    async with seeded_db.session() as s:
        assert (await s.get(Staff, hiba_id)).created_by_id == admin_id       # type: ignore[union-attr]
    with pytest.raises(Conflict):
        await staff_auth.create("حد تاني", "01112223333", StaffRole.STAFF, created_by=admin_id)
    with pytest.raises(WeakPassword):
        await staff_auth.create("أدمن", "01000000002", StaffRole.ADMIN, created_by=None, password="weak")


async def test_the_admin_gives_a_new_password_and_deletes(auth: tuple[StaffAuth, Sessions],
                                                           seeded_db: Database) -> None:
    staff_auth, sessions = auth
    staff_id = await nour(seeded_db, must_change=False)
    done = await staff_auth.sign_in("01012345678", "Temp1234", UA, None)
    fresh = await staff_auth.reset_password(staff_id)
    assert len(fresh) == 12 and not set(fresh) & set("0O1lI")              # read out by hand: no look-alikes
    with pytest.raises(Unauthorized):                                     # forgot it: every session ends
        await sessions.authenticate(done.session.access.token, Audience.STAFF)
    with pytest.raises(BadCredentials):
        await staff_auth.sign_in("01012345678", "Temp1234", UA, None)
    again = await staff_auth.sign_in("01012345678", fresh, UA, None)
    assert again.must_change_password

    await staff_auth.delete(staff_id)
    with pytest.raises(BadCredentials):
        await staff_auth.sign_in("01012345678", fresh, UA, None)
    async with seeded_db.session() as s:
        row = await s.get(Staff, staff_id)
    assert row is not None and (row.full_name, row.phone, row.deleted_at is not None) == ("موظف محذوف", None, True)
    new_id, _ = await staff_auth.create("نور تانية", "01012345678", StaffRole.STAFF, created_by=None)
    assert new_id != staff_id                                               # the number is free again
