"""The admin's "الموظفين" page: the team list, adding someone, a new password for someone who forgot theirs,
disabling, enabling and deleting (auth/staff.py does the account work; this adds the rules and the audit trail).

    add             name + mobile number + role → a generated temporary password, shown to the admin ONCE to hand
                    over; the first sign-in must change it (typed twice)
    new password    the same, for someone who forgot theirs: every session of theirs ends
    disable         no sign-in until enabled again; every session ends now
    delete          for good: name and number wiped (the number can be used again), their history kept

An admin can't do the last three to their own account (they would lock themselves out); their own password is
changed like anyone's. Every action is written to the audit log — never the password itself.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from daleel.auth.sessions import Principal
from daleel.auth.staff import StaffAuth
from daleel.core.clock import Clock
from daleel.core.errors import Forbidden, NotFound
from daleel.db.models import AuditLog, Staff
from daleel.db.session import Database
from daleel.domain.enums import ActorType, StaffRole

Status = Literal["active", "must_change", "locked", "disabled"]


class MemberIn(BaseModel):
    """Input: POST /staff/team (the admin's "إضافة موظف")."""
    full_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=6, max_length=20)
    role: StaffRole = StaffRole.STAFF


class Member(BaseModel):
    """Output: one row of the team list."""
    id: uuid.UUID
    full_name: str
    phone: str | None              # as people write it: "01012345678"
    role: StaffRole
    status: Status                 # must_change = hasn't signed in with the temporary password yet
    last_login_at: datetime | None
    created_at: datetime
    is_me: bool                    # the admin's own row: no disable / delete / new password on it


class TeamOut(BaseModel):
    members: list[Member]


class PasswordOut(BaseModel):
    """Output of add / new password: the temporary password, shown once and never again (only its hash is kept)."""
    member: Member
    temporary_password: str


class Team:
    def __init__(self, db: Database, staff: StaffAuth, clock: Clock) -> None:
        self._db = db
        self._staff = staff
        self._clock = clock

    async def members(self, me: Principal) -> TeamOut:
        """Everyone not deleted: admins first, then by name."""
        async with self._db.session() as s:
            rows = (await s.scalars(select(Staff).where(Staff.deleted_at.is_(None))
                                    .order_by(Staff.role, Staff.full_name))).all()
        now = self._clock.now_utc()
        return TeamOut(members=[self._member(r, me, now) for r in rows])

    async def add(self, me: Principal, body: MemberIn) -> PasswordOut:
        staff_id, secret = await self._staff.create(body.full_name, body.phone, body.role, created_by=me.subject_id)
        assert secret is not None
        member = await self._one(me, staff_id)
        await self._audit(me, "staff.create", staff_id, after={"role": body.role.value, "phone": member.phone})
        return PasswordOut(member=member, temporary_password=secret)

    async def new_password(self, me: Principal, staff_id: uuid.UUID) -> PasswordOut:
        self._not_me(me, staff_id)
        secret = await self._staff.reset_password(staff_id)
        await self._audit(me, "staff.reset_password", staff_id)
        return PasswordOut(member=await self._one(me, staff_id), temporary_password=secret)

    async def disable(self, me: Principal, staff_id: uuid.UUID) -> Member:
        self._not_me(me, staff_id)
        ended = await self._staff.disable(staff_id)
        await self._audit(me, "staff.disable", staff_id, after={"sessions_ended": ended})
        return await self._one(me, staff_id)

    async def enable(self, me: Principal, staff_id: uuid.UUID) -> Member:
        self._not_me(me, staff_id)
        await self._staff.enable(staff_id)
        await self._audit(me, "staff.enable", staff_id)
        return await self._one(me, staff_id)

    async def delete(self, me: Principal, staff_id: uuid.UUID) -> None:
        self._not_me(me, staff_id)
        before = await self._one(me, staff_id)
        await self._staff.delete(staff_id)
        await self._audit(me, "staff.delete", staff_id, before={"full_name": before.full_name, "phone": before.phone,
                                                                "role": before.role.value})

    # ------------------------------------------------------------------------------------------------ helpers
    @staticmethod
    def _not_me(me: Principal, staff_id: uuid.UUID) -> None:
        if me.subject_id == staff_id:
            raise Forbidden("مينفعش تعمل كده على حسابك. باسوردك بتغيّره من حسابك.")

    async def _one(self, me: Principal, staff_id: uuid.UUID) -> Member:
        async with self._db.session() as s:
            row = await s.get(Staff, staff_id)
        if row is None or row.deleted_at is not None:
            raise NotFound("الموظف ده مش موجود.")
        return self._member(row, me, self._clock.now_utc())

    @staticmethod
    def _member(r: Staff, me: Principal, now: datetime) -> Member:
        status: Status = ("disabled" if r.disabled_at is not None
                          else "locked" if r.locked_until is not None and r.locked_until > now
                          else "must_change" if r.must_change_password else "active")
        return Member(id=r.id, full_name=r.full_name, phone=local_phone(r.phone), role=r.role, status=status,
                      last_login_at=r.last_login_at, created_at=r.created_at, is_me=r.id == me.subject_id)

    async def _audit(self, me: Principal, action: str, staff_id: uuid.UUID, *,
                     before: dict[str, object] | None = None, after: dict[str, object] | None = None) -> None:
        async with self._db.session() as s:
            s.add(AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.STAFF, actor_id=str(me.subject_id),
                           action=action, entity_type="staff", entity_id=str(staff_id), before=before, after=after))
            await s.commit()


def local_phone(e164: str | None) -> str | None:
    """"+201012345678" → "01012345678" (how people write it in Egypt); other countries keep their code."""
    if e164 is None:
        return None
    return "0" + e164[3:] if e164.startswith("+20") else e164
