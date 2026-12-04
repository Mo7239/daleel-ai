"""Customer accounts: sign up, confirm, sign in, forgotten password, and a second contact from the dashboard.

Nobody learns who is registered — not from the answer, not from its timing, not from the cooldown:
  sign up with a contact that already has an account  → the owner gets an "you already have an account" email
                                                         and the screen says "we sent you a code", as always
  forgotten password for an unknown contact           → nothing is sent, the screen says the same thing
  wrong contact or wrong password at sign-in           → one message, one argon2 verify either way

A customer row is created only when the code is confirmed (the signup waits in Redis until then), so every
customer has at least one VERIFIED contact, and only verified contacts can sign in.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.exc import IntegrityError

from daleel.auth.codes import CodeRejected, CodeSent, VerificationCodes
from daleel.auth.contacts import Contact, InvalidContact, contact, login_identifier, normalize_email, normalize_phone
from daleel.auth.lockout import BadCredentials, ensure_not_locked, record_failure, record_success
from daleel.auth.passwords import Passwords, check_strength
from daleel.auth.senders import CodePurpose, ContactNotSupported, Notice, Senders
from daleel.auth.sessions import IssuedSession, Principal, Sessions
from daleel.auth.signups import PendingSignup, PendingSignups
from daleel.core.clock import Clock
from daleel.core.config import AuthSettings
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import Customer
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import ContactKind, NotifyChannel, RevokeReason, SessionSubject

log = get_logger(__name__)


class WrongPassword(ValidationFailed):
    """The current password typed on the account page is wrong (422, not 401: the session itself is fine)."""
    code = "wrong_password"
    default_message_ar = "الباسورد الحالي مش صح."

_CHANNEL_OF = {ContactKind.EMAIL: NotifyChannel.EMAIL, ContactKind.PHONE: NotifyChannel.SMS}


@dataclass(frozen=True, slots=True)
class Registration:
    """The signup form. At least one contact; the code goes to the email when email is live, else the phone."""
    full_name: str
    email: str | None
    phone: str | None
    password: str
    marketing_opt_in: bool = False          # "send me offers" — unchecked unless the customer ticks it


@dataclass(frozen=True, slots=True)
class CustomerView:
    """The customer's own account, for /me and the dashboard (their own contacts, in full)."""
    id: uuid.UUID
    full_name: str
    first_name: str
    email: str | None
    email_verified: bool
    phone: str | None
    phone_verified: bool
    notify_channel: NotifyChannel
    marketing_email: bool
    marketing_whatsapp: bool


@dataclass(frozen=True, slots=True)
class SignedIn:
    session: IssuedSession
    customer: CustomerView


class CustomerAccounts:
    def __init__(self, db: Database, passwords: Passwords, codes: VerificationCodes, signups: PendingSignups,
                 senders: Senders, sessions: Sessions, settings: AuthSettings, clock: Clock) -> None:
        self._db = db
        self._passwords = passwords
        self._codes = codes
        self._signups = signups
        self._senders = senders
        self._sessions = sessions
        self._s = settings
        self._clock = clock

    # ---------------------------------------------------------------- sign up
    async def register(self, form: Registration, client_ip: str | None) -> CodeSent:
        full_name = " ".join(form.full_name.split())
        if not 2 <= len(full_name) <= 80:
            raise ValidationFailed("اكتب اسمك (من حرفين لـ 80 حرف).")
        email = normalize_email(form.email) if form.email and form.email.strip() else None
        phone = normalize_phone(form.phone) if form.phone and form.phone.strip() else None
        if email is None and phone is None:
            raise ValidationFailed("محتاجين إيميل أو رقم موبايل.")
        if phone is None:                       # the sales team needs a number to call (verified by SMS later)
            raise ValidationFailed("رقم الموبايل مطلوب، علشان فريق المبيعات يقدر يتواصل معاك.")
        check_strength(form.password)
        verify = self._verify_contact(email, phone)
        password_hash = self._passwords.hash(form.password)                # always: both paths take the same time

        if await self._owner_of(verify) is not None:
            log.info("signup_for_existing_account", kind=verify.kind.value)
            return await self._codes.send(CodePurpose.SIGNUP, verify, client_ip, instead=Notice.ACCOUNT_EXISTS)
        await self._signups.put(PendingSignup(
            full_name=full_name, first_name=full_name.split()[0], verify_kind=verify.kind, email=email, phone=phone,
            password_hash=password_hash, notify_channel=_CHANNEL_OF[verify.kind],
            marketing_opt_in=form.marketing_opt_in, requested_at=self._clock.now_utc()))
        return await self._codes.send(CodePurpose.SIGNUP, verify, client_ip)

    async def confirm_signup(self, kind: ContactKind, raw: str, code: str, user_agent: str | None,
                             ip: str | None) -> SignedIn:
        to = contact(kind, raw)
        await self._codes.verify(CodePurpose.SIGNUP, to, code)
        pending = await self._signups.take(to)
        if pending is None:
            raise CodeRejected("وقت التسجيل خلص، سجّل من جديد.")
        now = self._clock.now_utc()
        is_email = pending.verify_kind is ContactKind.EMAIL
        customer = Customer(
            full_name=pending.full_name, first_name=pending.first_name, email=pending.email, phone_e164=pending.phone,
            email_verified_at=now if is_email else None, phone_verified_at=None if is_email else now,
            notify_channel=pending.notify_channel, password_hash=pending.password_hash, last_login_at=now,
            marketing_email=pending.marketing_opt_in and pending.notify_channel is NotifyChannel.EMAIL)
        try:
            async with UnitOfWork(self._db) as uow:
                uow.session.add(customer)
                await uow.flush()
                await self._release_unverified(uow, to, keep=customer.id)
                await uow.commit()
        except IntegrityError as exc:                                     # verified by someone else meanwhile
            raise Conflict("الإيميل ده اتسجل خلاص. ادخل بيه أو رجّع الباسورد.") from exc
        log.info("customer_registered", customer=str(customer.id), kind=to.kind.value)
        return await self._signed_in(customer, user_agent, ip)

    async def resend_signup(self, kind: ContactKind, raw: str, client_ip: str | None) -> CodeSent:
        """"Send the code again": a new code only when a signup is really waiting; otherwise the same answer."""
        to = contact(kind, raw)
        waiting = await self._signups.exists(to)
        return await self._codes.send(CodePurpose.SIGNUP, to, client_ip, silent=not waiting)

    # ---------------------------------------------------------------- sign in
    async def sign_in(self, identifier: str, password: str, user_agent: str | None, ip: str | None) -> SignedIn:
        try:
            who = login_identifier(identifier)
        except InvalidContact:
            self._passwords.verify(None, password)
            raise BadCredentials() from None
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            customer = await uow.session.scalar(select(Customer).where(_verified(who), Customer.deleted_at.is_(None))
                                                .with_for_update())
            if customer is None:
                self._passwords.verify(None, password)
                raise BadCredentials()
            ensure_not_locked(customer, now)
            if not self._passwords.verify(customer.password_hash, password):
                record_failure(customer, now, self._s)
                await uow.commit()
                raise BadCredentials()
            record_success(customer, now)
            if self._passwords.needs_rehash(customer.password_hash):
                customer.password_hash = self._passwords.hash(password)
            await uow.commit()
        return await self._signed_in(customer, user_agent, ip)

    # ---------------------------------------------------------------- forgotten password
    async def forgot_password(self, identifier: str, client_ip: str | None) -> CodeSent:
        """Always "if the account exists, a code is on its way" — a code goes out only when it does."""
        to = login_identifier(identifier)
        exists = await self._owner_of(to) is not None
        return await self._codes.send(CodePurpose.RESET, to, client_ip, silent=not exists)

    async def reset_password(self, identifier: str, code: str, new_password: str, user_agent: str | None,
                             ip: str | None) -> SignedIn:
        check_strength(new_password)
        to = login_identifier(identifier)
        await self._codes.verify(CodePurpose.RESET, to, code)
        async with UnitOfWork(self._db) as uow:
            customer = await uow.session.scalar(select(Customer).where(_verified(to), Customer.deleted_at.is_(None))
                                                .with_for_update())
            if customer is None:
                raise CodeRejected()
            customer.password_hash = self._passwords.hash(new_password)
            record_success(customer, self._clock.now_utc())              # also lifts a lockout
            await uow.commit()
        await self._sessions.revoke_all(SessionSubject.CUSTOMER, customer.id, RevokeReason.PASSWORD_CHANGED)
        await self._notify(to, Notice.PASSWORD_CHANGED)
        return await self._signed_in(customer, user_agent, ip)

    # ---------------------------------------------------------------- a second contact (dashboard)
    async def start_contact(self, principal: Principal, kind: ContactKind, raw: str,
                            client_ip: str | None) -> CodeSent:
        to = contact(kind, raw)
        mine = await self._get(principal.subject_id)
        if _verified_value(mine, kind) == to.value:
            raise ValidationFailed("الوسيلة دي متأكدة عندك بالفعل.")
        owner = await self._owner_of(to)
        scope = str(principal.subject_id)
        if owner is not None:                                             # someone else's: tell THEM, show the same
            return await self._codes.send(CodePurpose.CONTACT, to, client_ip, scope=scope,
                                          instead=Notice.ACCOUNT_EXISTS)
        return await self._codes.send(CodePurpose.CONTACT, to, client_ip, scope=scope)

    async def confirm_contact(self, principal: Principal, kind: ContactKind, raw: str, code: str) -> CustomerView:
        to = contact(kind, raw)
        await self._codes.verify(CodePurpose.CONTACT, to, code, scope=str(principal.subject_id))
        now = self._clock.now_utc()
        try:
            async with UnitOfWork(self._db) as uow:
                customer = await uow.session.get(Customer, principal.subject_id, with_for_update=True)
                if customer is None or customer.deleted_at is not None:
                    raise NotFound()
                if kind is ContactKind.EMAIL:
                    customer.email, customer.email_verified_at = to.value, now
                else:
                    customer.phone_e164, customer.phone_verified_at = to.value, now
                await self._release_unverified(uow, to, keep=customer.id)
                await uow.commit()
        except IntegrityError as exc:
            raise Conflict("الوسيلة دي اتأكدت على حساب تاني.") from exc
        return _view(customer)

    async def me(self, customer_id: uuid.UUID) -> CustomerView:
        return _view(await self._get(customer_id))

    # ---------------------------------------------------------------- the account page (بياناتي)
    async def update_profile(self, customer_id: uuid.UUID, *, full_name: str | None = None,
                             phone: str | None = None) -> CustomerView:
        """The name, and the mobile number the sales team calls. A new number is saved UNVERIFIED (SMS comes later)
        and can't be one another account has verified. The same values again change nothing."""
        name = " ".join(full_name.split()) if full_name is not None else None
        if name is not None and not 2 <= len(name) <= 80:
            raise ValidationFailed("اكتب اسمك (من حرفين لـ 80 حرف).")
        number = normalize_phone(phone) if phone is not None else None
        async with UnitOfWork(self._db) as uow:
            customer = await uow.session.get(Customer, customer_id, with_for_update=True)
            if customer is None or customer.deleted_at is not None or customer.is_guest:
                raise NotFound()
            if name is not None and name != customer.full_name:
                customer.full_name, customer.first_name = name, name.split()[0]
            if number is not None and number != customer.phone_e164:
                taken = await uow.session.scalar(select(Customer.id).where(Customer.verified_phone == number,
                                                                           Customer.id != customer_id))
                if taken is not None:
                    raise Conflict("الرقم ده متسجل ومتأكد على حساب تاني.")
                customer.phone_e164, customer.phone_verified_at = number, None
            await uow.commit()
            return _view(customer)

    async def change_password(self, principal: Principal, current: str, new: str) -> int:
        """Needs the current password (an open laptop can't take the account). Ends every OTHER session and emails a
        heads-up. Wrong current passwords count toward the same lockout as sign-in. Output: sessions ended."""
        check_strength(new)
        if new == current:
            raise ValidationFailed("الباسورد الجديد لازم يختلف عن الحالي.")
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            customer = await uow.session.get(Customer, principal.subject_id, with_for_update=True)
            if customer is None or customer.deleted_at is not None:
                raise NotFound()
            ensure_not_locked(customer, now)
            if not self._passwords.verify(customer.password_hash, current):
                record_failure(customer, now, self._s)
                await uow.commit()
                raise WrongPassword()
            customer.password_hash = self._passwords.hash(new)
            record_success(customer, now)
            email = customer.verified_email               # read before commit (it expires the row)
            await uow.commit()
        ended = await self._sessions.revoke_all(SessionSubject.CUSTOMER, principal.subject_id,
                                                RevokeReason.PASSWORD_CHANGED, keep=principal.session_id)
        if email:
            await self._notify(Contact(ContactKind.EMAIL, email), Notice.PASSWORD_CHANGED)
        log.info("customer_password_changed", ended_sessions=ended)
        return ended

    # ---------------------------------------------------------------- internals
    def _verify_contact(self, email: str | None, phone: str | None) -> Contact:
        if email is not None and self._senders.is_live(ContactKind.EMAIL):
            return Contact(ContactKind.EMAIL, email)
        if phone is not None and self._senders.is_live(ContactKind.PHONE):
            return Contact(ContactKind.PHONE, phone)
        raise ContactNotSupported()

    async def _owner_of(self, to: Contact) -> uuid.UUID | None:
        async with self._db.session() as s:
            found: uuid.UUID | None = await s.scalar(select(Customer.id).where(_verified(to)))
            return found

    async def _get(self, customer_id: uuid.UUID) -> Customer:
        async with self._db.session() as s:
            customer = await s.get(Customer, customer_id)
        if customer is None or customer.deleted_at is not None:
            raise NotFound()
        return customer

    @staticmethod
    async def _release_unverified(uow: UnitOfWork, to: Contact, keep: uuid.UUID) -> None:
        """Whoever verifies a contact owns it: other accounts that only TYPED it lose it (each still has a verified
        contact of its own, so the 'at least one contact' rule holds)."""
        column = Customer.email if to.kind is ContactKind.EMAIL else Customer.phone_e164
        verified_at = Customer.email_verified_at if to.kind is ContactKind.EMAIL else Customer.phone_verified_at
        await uow.session.execute(update(Customer).where(column == to.value, verified_at.is_(None), Customer.id != keep)
                                  .values({column: None}))

    async def _signed_in(self, customer: Customer, user_agent: str | None, ip: str | None) -> SignedIn:
        session = await self._sessions.open(SessionSubject.CUSTOMER, customer.id, None, user_agent, ip)
        return SignedIn(session, _view(customer))

    async def _notify(self, to: Contact, notice: Notice) -> None:
        """Best effort: a security notice that fails to send must not undo a password change."""
        try:
            await self._senders.for_contact(to).send_notice(to, notice)
        except Exception as exc:                                         # noqa: BLE001 — logged, never raised
            log.warning("notice_failed", notice=notice.value, error=type(exc).__name__)


def _verified(to: Contact) -> ColumnElement[bool]:
    column = Customer.verified_email if to.kind is ContactKind.EMAIL else Customer.verified_phone
    return (column == to.value) & Customer.is_synthetic.is_(False)       # simulator customers never sign in


def _verified_value(c: Customer, kind: ContactKind) -> str | None:
    return c.verified_email if kind is ContactKind.EMAIL else c.verified_phone


def _view(c: Customer) -> CustomerView:
    return CustomerView(c.id, c.full_name, c.first_name, c.email, c.email_verified_at is not None, c.phone_e164,
                        c.phone_verified_at is not None, c.notify_channel, c.marketing_email, c.marketing_whatsapp)
