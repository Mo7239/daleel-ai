"""Customer accounts end to end (real MySQL + Redis): nobody learns who is registered, and every path is single-use."""
from __future__ import annotations

from datetime import timedelta

import pytest
from argon2 import PasswordHasher
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select

from daleel.auth.codes import CodeRejected, VerificationCodes
from daleel.auth.customers import CustomerAccounts, Registration, SignedIn
from daleel.auth.keys import Keys
from daleel.auth.lockout import AccountLocked, BadCredentials
from daleel.auth.passwords import Passwords, WeakPassword
from daleel.auth.senders import CodePurpose, ContactNotSupported, Notice, Senders
from daleel.auth.sessions import Sessions
from daleel.auth.signups import PendingSignups
from daleel.auth.tokens import AccessTokens, Audience
from daleel.core.clock import FixedClock
from daleel.core.config import AuthSettings
from daleel.core.errors import Unauthorized, ValidationFailed
from daleel.db.models import Customer
from daleel.db.session import Database
from daleel.domain.enums import ContactKind, NotifyChannel
from tests.integration.auth.conftest import SECRET, RecordingSender

SETTINGS = AuthSettings(jwt_secret=SecretStr(SECRET))
PASSWORDS = Passwords(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
UA, IP = "Chrome on Windows", "41.33.12.7"
SARA = Registration(full_name="  سارة   مصطفى ", email="Sara.Mostafa@Gmail.com", phone="010 1234 5678",
                    password="Daleel2026", marketing_opt_in=True)


class World:
    def __init__(self, db: Database, redis: Redis, keys: Keys, clock: FixedClock, ns: str) -> None:
        self.inbox = RecordingSender()
        self.clock = clock
        senders = Senders({ContactKind.EMAIL: self.inbox}, [ContactKind.EMAIL])
        self.sessions = Sessions(db, AccessTokens(SETTINGS, clock), SETTINGS, clock)
        self.accounts = CustomerAccounts(
            db, PASSWORDS, VerificationCodes(redis, keys, senders, SETTINGS, clock, namespace=ns),
            PendingSignups(redis, keys, SETTINGS, namespace=ns), senders, self.sessions, SETTINGS, clock)
        self.db = db

    def code_for(self, purpose: CodePurpose) -> str:
        return next(c for _, p, c in reversed(self.inbox.codes) if p is purpose)

    async def signed_up(self, form: Registration = SARA) -> SignedIn:
        await self.accounts.register(form, IP)
        return await self.accounts.confirm_signup(ContactKind.EMAIL, form.email or "",
                                                  self.code_for(CodePurpose.SIGNUP), UA, IP)


@pytest.fixture
def world(seeded_db: Database, redis: Redis, keys: Keys, clock: FixedClock, namespace: str) -> World:
    return World(seeded_db, redis, keys, clock, namespace)


async def test_sign_up_confirm_and_use_the_session(world: World) -> None:
    sent = await world.accounts.register(SARA, IP)
    assert sent.to == "s***@gmail.com"
    async with world.db.session() as s:
        assert await s.scalar(select(Customer)) is None                     # nothing before the code
    done = await world.accounts.confirm_signup(ContactKind.EMAIL, "sara.mostafa@gmail.com",
                                               world.code_for(CodePurpose.SIGNUP), UA, IP)
    me = done.customer
    assert (me.full_name, me.first_name, me.email, me.email_verified) == ("سارة مصطفى", "سارة",
                                                                          "sara.mostafa@gmail.com", True)
    assert (me.phone, me.phone_verified, me.notify_channel, me.marketing_email) == (
        "+201012345678", False, NotifyChannel.EMAIL, True)                 # phone kept, not verified
    who = await world.sessions.authenticate(done.session.access.token, Audience.WEB)
    assert who.subject_id == me.id


async def test_signing_up_again_tells_the_owner_not_the_stranger(world: World) -> None:
    await world.signed_up()
    stranger = Registration("حد تاني", "sara.mostafa@gmail.com", "01155556666", "Other2026")
    sent = await world.accounts.register(stranger, "9.9.9.9")
    assert sent.to == "s***@gmail.com"                                      # the stranger sees the usual screen
    assert world.inbox.notices[-1][1] is Notice.ACCOUNT_EXISTS              # Sara gets a heads-up
    with pytest.raises(CodeRejected):                                       # and no code can ever confirm it
        await world.accounts.confirm_signup(ContactKind.EMAIL, "sara.mostafa@gmail.com", "123456", UA, IP)


async def test_a_typed_phone_does_not_lock_its_owner_out(world: World) -> None:
    await world.signed_up()                                                 # Sara typed 010... without verifying
    other = Registration("كريم عادل", "karim@example.com", "01012345678", "Karim2026")
    await world.accounts.register(other, IP)
    done = await world.accounts.confirm_signup(ContactKind.EMAIL, "karim@example.com",
                                               world.code_for(CodePurpose.SIGNUP), UA, IP)
    assert done.customer.phone == "+201012345678"                           # both typed it; nobody owns it yet


async def test_sign_up_rules(world: World) -> None:
    with pytest.raises(ValidationFailed):
        await world.accounts.register(Registration("سارة", None, None, "Daleel2026"), IP)
    with pytest.raises(WeakPassword):
        await world.accounts.register(Registration("سارة", "s@example.com", "01012345678", "short"), IP)
    with pytest.raises(ValidationFailed, match="رقم الموبايل مطلوب"):     # no number: sales can't call
        await world.accounts.register(Registration("سارة", "s@example.com", None, "Daleel2026"), IP)
    with pytest.raises(ContactNotSupported):                                # phone-only while SMS isn't live
        await world.accounts.register(Registration("سارة", None, "01012345678", "Daleel2026"), IP)


async def test_sign_in_by_email_lockout_and_one_message(world: World) -> None:
    await world.signed_up()
    done = await world.accounts.sign_in(" SARA.mostafa@gmail.com", "Daleel2026", UA, IP)
    assert done.customer.first_name == "سارة"
    for wrong in [("sara.mostafa@gmail.com", "nope1234"), ("01012345678", "Daleel2026"),   # unverified phone
                  ("nobody@example.com", "Daleel2026"), ("not a contact", "Daleel2026")]:
        with pytest.raises(BadCredentials) as err:
            await world.accounts.sign_in(*wrong, UA, IP)
        assert err.value.message_ar == "بيانات الدخول غلط."
    for _ in range(4):
        with pytest.raises(BadCredentials):
            await world.accounts.sign_in("sara.mostafa@gmail.com", "nope1234", UA, IP)
    with pytest.raises(AccountLocked):
        await world.accounts.sign_in("sara.mostafa@gmail.com", "Daleel2026", UA, IP)


async def test_forgot_password_looks_the_same_and_resets_everything(world: World) -> None:
    first = await world.signed_up()
    known = await world.accounts.forgot_password("sara.mostafa@gmail.com", IP)
    unknown = await world.accounts.forgot_password("nobody@example.com", IP)
    assert (known.expires_in_s, known.resend_after_s) == (unknown.expires_in_s, unknown.resend_after_s)
    assert [c.value for c, p, _ in world.inbox.codes if p is CodePurpose.RESET] == ["sara.mostafa@gmail.com"]
    with pytest.raises(WeakPassword):
        await world.accounts.reset_password("sara.mostafa@gmail.com", "000000", "weak", UA, IP)
    done = await world.accounts.reset_password("sara.mostafa@gmail.com", world.code_for(CodePurpose.RESET),
                                               "NewPass2026", UA, IP)
    with pytest.raises(Unauthorized):                                       # the old device is logged out
        await world.sessions.authenticate(first.session.access.token, Audience.WEB)
    await world.sessions.authenticate(done.session.access.token, Audience.WEB)
    assert world.inbox.notices[-1][1] is Notice.PASSWORD_CHANGED
    await world.accounts.sign_in("sara.mostafa@gmail.com", "NewPass2026", UA, IP)


async def test_a_second_contact_is_bound_to_the_account(world: World) -> None:
    sara = await world.signed_up()
    karim = await world.signed_up(Registration("كريم عادل", "karim@example.com", "01112345678", "Karim2026"))
    sara_p = await world.sessions.authenticate(sara.session.access.token, Audience.WEB)
    karim_p = await world.sessions.authenticate(karim.session.access.token, Audience.WEB)
    await world.accounts.start_contact(sara_p, ContactKind.EMAIL, "sara.work@example.com", IP)
    code = world.code_for(CodePurpose.CONTACT)
    with pytest.raises(CodeRejected):                                       # Sara's code is useless to Karim
        await world.accounts.confirm_contact(karim_p, ContactKind.EMAIL, "sara.work@example.com", code)
    world.clock.advance(timedelta(seconds=61))
    await world.accounts.start_contact(sara_p, ContactKind.EMAIL, "sara.work@example.com", IP)
    view = await world.accounts.confirm_contact(sara_p, ContactKind.EMAIL, "sara.work@example.com",
                                                world.code_for(CodePurpose.CONTACT))
    assert (view.email, view.email_verified) == ("sara.work@example.com", True)
    with pytest.raises(ValidationFailed):
        await world.accounts.start_contact(sara_p, ContactKind.EMAIL, "sara.work@example.com", IP)
