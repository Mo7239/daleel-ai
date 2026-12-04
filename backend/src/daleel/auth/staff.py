"""Staff sign-in: mobile number + password only, the lockout, the first-login password change, and the account
actions behind the admin's "الموظفين" page (services/team.py adds who may do them, and the audit trail).

Admins create staff accounts with a temporary password; until it is changed the session can do nothing else
(`Principal.must_change_password`, enforced by the API). Changing the password ends every OTHER session; a reset by
the admin, disabling or deleting ends them ALL.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from daleel.auth.contacts import InvalidContact, normalize_phone
from daleel.auth.lockout import BadCredentials, ensure_not_locked, record_failure, record_success
from daleel.auth.passwords import Passwords, WeakPassword, check_strength, temporary_password
from daleel.auth.sessions import IssuedSession, Principal, Sessions
from daleel.core.clock import Clock
from daleel.core.config import AuthSettings
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import Staff
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import RevokeReason, SessionSubject, StaffRole

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class StaffSignIn:
    session: IssuedSession
    role: StaffRole
    must_change_password: bool       # the dashboard opens the "choose your password" screen first
    first_name: str


class StaffAuth:
    def __init__(self, db: Database, passwords: Passwords, sessions: Sessions, settings: AuthSettings,
                 clock: Clock) -> None:
        self._db = db
        self._passwords = passwords
        self._sessions = sessions
        self._s = settings
        self._clock = clock

    async def create(self, full_name: str, phone: str, role: StaffRole, *, created_by: uuid.UUID | None,
                     password: str | None = None) -> tuple[uuid.UUID, str | None]:
        """A new staff account. Without `password` a temporary one is generated: it is returned ONCE (the admin
        hands it over) and must be changed at first sign-in. Returns (id, temporary password or None)."""
        name = " ".join(full_name.split())
        if not 2 <= len(name) <= 80:
            raise ValidationFailed("اكتب اسم الموظف (من حرفين لـ 80 حرف).")
        login = normalize_phone(phone)
        temporary = password is None
        secret = temporary_password() if password is None else password
        if not temporary:
            check_strength(secret)
        staff = Staff(full_name=name, phone=login, role=role, password_hash=self._passwords.hash(secret),
                      must_change_password=temporary, created_by_id=created_by)
        try:
            async with UnitOfWork(self._db) as uow:
                uow.session.add(staff)
                await uow.commit()
        except IntegrityError as exc:
            raise PhoneTaken() from exc
        log.info("staff_created", staff=str(staff.id), role=role.value, by=str(created_by) if created_by else "cli")
        return staff.id, secret if temporary else None

    async def sign_in(self, phone: str, password: str, user_agent: str | None, ip: str | None) -> StaffSignIn:
        try:
            login = normalize_phone(phone)
        except InvalidContact:
            self._passwords.verify(None, password)               # same time as a real check
            raise BadCredentials() from None
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            staff = await uow.session.scalar(select(Staff).where(Staff.phone == login).with_for_update())
            if staff is None or not staff.can_log_in:
                self._passwords.verify(None, password)
                raise BadCredentials()
            ensure_not_locked(staff, now)
            if not self._passwords.verify(staff.password_hash, password):
                locked = record_failure(staff, now, self._s)
                await uow.commit()
                log.info("staff_login_failed", staff=str(staff.id), locked=locked)
                raise BadCredentials()
            record_success(staff, now)
            if self._passwords.needs_rehash(staff.password_hash):
                staff.password_hash = self._passwords.hash(password)
            await uow.commit()
            staff_id, role, must_change, name = staff.id, staff.role, staff.must_change_password, staff.full_name
        session = await self._sessions.open(SessionSubject.STAFF, staff_id, role, user_agent, ip)
        return StaffSignIn(session, role, must_change, name.split()[0])

    async def change_password(self, principal: Principal, current: str, new: str) -> None:
        """Needs the current password (a stolen open laptop can't lock the owner out). Ends the other sessions."""
        check_strength(new)
        if new == current:
            raise WeakPassword("اختار باسورد جديد غير المؤقت.")
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            staff = await uow.session.scalar(select(Staff).where(Staff.id == principal.subject_id).with_for_update())
            if staff is None or not staff.can_log_in:
                raise BadCredentials()
            ensure_not_locked(staff, now)
            if not self._passwords.verify(staff.password_hash, current):
                record_failure(staff, now, self._s)
                await uow.commit()
                raise BadCredentials("الباسورد الحالي غلط.")
            staff.password_hash = self._passwords.hash(new)
            staff.must_change_password = False
            await uow.commit()
        await self._sessions.revoke_all(SessionSubject.STAFF, principal.subject_id, RevokeReason.PASSWORD_CHANGED,
                                        keep=principal.session_id)

    async def profile(self, staff_id: uuid.UUID) -> Staff:
        """The signed-in staff member's own row (the dashboard's header)."""
        async with self._db.session() as s:
            staff = await s.get(Staff, staff_id)
        if staff is None or staff.deleted_at is not None:
            raise NotFound("الموظف ده مش موجود.")
        return staff

    async def reset_password(self, staff_id: uuid.UUID) -> str:
        """The admin's "باسورد جديد" for someone who forgot theirs: a new temporary password (returned ONCE), to be
        changed at the next sign-in; every session ends and a lockout is lifted."""
        secret = temporary_password()
        async with UnitOfWork(self._db) as uow:
            staff = await self._live(uow, staff_id)
            staff.password_hash = self._passwords.hash(secret)
            staff.must_change_password = True
            staff.failed_login_count = 0
            staff.locked_until = None
            await uow.commit()
        await self._sessions.revoke_all(SessionSubject.STAFF, staff_id, RevokeReason.PASSWORD_CHANGED)
        return secret

    async def disable(self, staff_id: uuid.UUID) -> int:
        """No sign-in, and every session ends now. Returns the sessions ended."""
        async with UnitOfWork(self._db) as uow:
            staff = await self._live(uow, staff_id)
            if staff.disabled_at is None:
                staff.disabled_at = self._clock.now_utc()
                await uow.commit()
        return await self._sessions.revoke_all(SessionSubject.STAFF, staff_id, RevokeReason.DISABLED)

    async def enable(self, staff_id: uuid.UUID) -> None:
        async with UnitOfWork(self._db) as uow:
            staff = await self._live(uow, staff_id)
            staff.disabled_at = None
            await uow.commit()

    async def delete(self, staff_id: uuid.UUID) -> None:
        """Gone for good: the name and number are wiped (the number is free for a new account), the row stays so
        what they did keeps pointing somewhere ("موظف محذوف"). Every session ends."""
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            staff = await self._live(uow, staff_id)
            staff.full_name = DELETED_NAME
            staff.phone = None
            staff.email = None
            staff.password_hash = NO_PASSWORD
            staff.disabled_at = staff.disabled_at or now
            staff.deleted_at = now
            await uow.commit()
        await self._sessions.revoke_all(SessionSubject.STAFF, staff_id, RevokeReason.DISABLED)

    @staticmethod
    async def _live(uow: UnitOfWork, staff_id: uuid.UUID) -> Staff:
        staff = await uow.session.scalar(select(Staff).where(Staff.id == staff_id).with_for_update())
        if staff is None or staff.deleted_at is not None:
            raise NotFound("الموظف ده مش موجود.")
        return staff


class PhoneTaken(Conflict):
    code = "phone_taken"
    default_message_ar = "فيه موظف بالرقم ده بالفعل."


DELETED_NAME = "موظف محذوف"
NO_PASSWORD = "!deleted"            # not an argon2 hash: no password ever matches it
