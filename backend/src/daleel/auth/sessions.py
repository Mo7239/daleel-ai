"""Login sessions: open, refresh (with rotation and theft detection), check on every request, revoke.

One `auth_session` row per login on one device, one `auth_refresh_token` row per token it handed out.
  refresh   the presented token is marked used and a new one issued, under a row lock (two parallel refreshes
            can't both rotate). A USED token coming back means a copy exists: the whole session is revoked —
            unless it is within `refresh_reuse_grace_s` of its use, which is just two tabs refreshing together.
  request   `authenticate` verifies the access token AND that its session is alive, so logout, "log out of all
            devices", a password change or a disabled staff account lock the token out immediately.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, select, update

from daleel.auth.tokens import AccessTokens, Audience, IssuedAccess, new_refresh_token, refresh_digest
from daleel.core.clock import Clock
from daleel.core.config import AuthSettings
from daleel.core.errors import Unauthorized
from daleel.core.logging import get_logger
from daleel.db.models import AuthSession, Customer, RefreshToken, Staff
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import RevokeReason, SessionSubject, StaffRole

log = get_logger(__name__)


class RefreshRetry(Unauthorized):
    """Another tab refreshed with the same token a moment ago: retry once (the browser now has the new cookie)."""
    code = "refresh_retry"


@dataclass(frozen=True, slots=True)
class Principal:
    """Who is calling, as the API sees it after `authenticate`. Never built from the request body."""
    subject: SessionSubject
    subject_id: uuid.UUID
    session_id: uuid.UUID
    role: StaffRole | None = None                # staff only, read from the DB (a role change applies at once)
    must_change_password: bool = False           # staff with a temporary password: only "change password" allowed


@dataclass(frozen=True, slots=True)
class IssuedSession:
    """What a login or refresh hands back: the access token for memory, the refresh token for the cookie."""
    session_id: uuid.UUID
    access: IssuedAccess
    refresh_token: str
    refresh_expires_at: datetime                 # the cookie's Expires


@dataclass(frozen=True, slots=True)
class SessionView:
    """One row of the "devices" page."""
    id: uuid.UUID
    created_at: datetime
    last_used_at: datetime
    user_agent: str | None
    ip: str | None
    current: bool


class Sessions:
    def __init__(self, db: Database, tokens: AccessTokens, settings: AuthSettings, clock: Clock) -> None:
        self._db = db
        self._tokens = tokens
        self._s = settings
        self._clock = clock

    async def open(self, subject: SessionSubject, subject_id: uuid.UUID, role: StaffRole | None,
                   user_agent: str | None, ip: str | None) -> IssuedSession:
        now = self._clock.now_utc()
        token = new_refresh_token()
        async with UnitOfWork(self._db) as uow:
            session = AuthSession(subject_type=subject, subject_id=subject_id, created_at=now, last_used_at=now,
                                  expires_at=now + timedelta(days=self._s.refresh_token_days),
                                  max_expires_at=now + timedelta(days=self._s.session_max_days),
                                  user_agent=(user_agent or None) and user_agent[:255], ip=ip)
            uow.session.add(session)
            await uow.flush()
            uow.session.add(RefreshToken(token_hash=refresh_digest(token), session_id=session.id, issued_at=now))
            await uow.commit()
        log.info("session_opened", subject=subject.value, session=str(session.id))
        return IssuedSession(session.id, self._tokens.issue(subject, subject_id, session.id, role), token,
                             session.expires_at)

    async def refresh(self, token: str, audience: Audience) -> IssuedSession:
        now = self._clock.now_utc()
        new_token = new_refresh_token()
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            row = await s.scalar(select(RefreshToken).where(RefreshToken.token_hash == refresh_digest(token))
                                 .with_for_update())
            if row is None:
                raise Unauthorized(reason="unknown refresh token")
            session = await s.scalar(select(AuthSession).where(AuthSession.id == row.session_id).with_for_update())
            if session is None or Audience.of(session.subject_type) is not audience or not session.is_alive(now):
                raise Unauthorized(reason="session ended")
            if row.used_at is not None:
                if now - row.used_at <= timedelta(seconds=self._s.refresh_reuse_grace_s):
                    raise RefreshRetry(reason="refreshed by another tab")
                self._revoke(session, now, RevokeReason.TOKEN_REUSE)
                await uow.commit()
                log.warning("refresh_token_reuse", session=str(session.id), subject=session.subject_type.value)
                raise Unauthorized(reason="refresh token reused: session revoked")
            role = await self._live_role(uow, session, now)
            row.used_at = now
            s.add(RefreshToken(token_hash=refresh_digest(new_token), session_id=session.id, issued_at=now))
            session.last_used_at = now
            session.expires_at = min(now + timedelta(days=self._s.refresh_token_days), session.max_expires_at)
            await uow.commit()
            subject, subject_id, expires = session.subject_type, session.subject_id, session.expires_at
        return IssuedSession(session.id, self._tokens.issue(subject, subject_id, session.id, role), new_token,
                             expires)

    async def authenticate(self, access_token: str, audience: Audience) -> Principal:
        """Every request: a valid token AND a live session (AND, for staff, an enabled account)."""
        claims = self._tokens.verify(access_token, audience)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            session = await s.get(AuthSession, claims.session_id)
            if session is None or session.subject_id != claims.subject_id or not session.is_alive(now):
                raise Unauthorized("الجلسة خلصت، ادخل تاني.", reason="session ended")
            if claims.subject is SessionSubject.CUSTOMER:
                return Principal(claims.subject, claims.subject_id, claims.session_id)
            staff = await s.get(Staff, claims.subject_id)
            if staff is None or not staff.can_log_in:
                raise Unauthorized(reason="staff account disabled")
            return Principal(claims.subject, claims.subject_id, claims.session_id, staff.role,
                             staff.must_change_password)

    async def logout(self, refresh_token: str) -> None:
        """This device only. Unknown or already-ended tokens are fine (logging out twice is not an error)."""
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            row = await uow.session.scalar(select(RefreshToken)
                                           .where(RefreshToken.token_hash == refresh_digest(refresh_token)))
            session = await uow.session.get(AuthSession, row.session_id) if row else None
            if session is not None and session.revoked_at is None:
                self._revoke(session, now, RevokeReason.LOGOUT)
                await uow.commit()

    async def revoke_all(self, subject: SessionSubject, subject_id: uuid.UUID, reason: RevokeReason,
                         keep: uuid.UUID | None = None) -> int:
        """End every live session of one account (except `keep`, the device doing it). Returns how many."""
        now = self._clock.now_utc()
        stmt = (update(AuthSession)
                .where(AuthSession.subject_type == subject, AuthSession.subject_id == subject_id,
                       AuthSession.revoked_at.is_(None))
                .values(revoked_at=now, revoke_reason=reason))
        if keep is not None:
            stmt = stmt.where(AuthSession.id != keep)
        async with UnitOfWork(self._db) as uow:
            ended = cast(CursorResult[Any], await uow.session.execute(stmt)).rowcount
            await uow.commit()
        log.info("sessions_revoked", subject=subject.value, reason=reason.value, count=ended)
        return int(ended)

    async def active(self, principal: Principal) -> list[SessionView]:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            rows = (await s.scalars(select(AuthSession).where(
                AuthSession.subject_type == principal.subject, AuthSession.subject_id == principal.subject_id,
                AuthSession.revoked_at.is_(None)).order_by(AuthSession.last_used_at.desc()))).all()
        return [SessionView(r.id, r.created_at, r.last_used_at, r.user_agent, r.ip, r.id == principal.session_id)
                for r in rows if r.is_alive(now)]

    # ---------------------------------------------------------------- internals
    @staticmethod
    def _revoke(session: AuthSession, now: datetime, reason: RevokeReason) -> None:
        session.revoked_at = now
        session.revoke_reason = reason

    async def _live_role(self, uow: UnitOfWork, session: AuthSession, now: datetime) -> StaffRole | None:
        """A refresh re-reads the account: a deleted customer or a disabled staff member gets no new token."""
        if session.subject_type is SessionSubject.CUSTOMER:
            customer = await uow.session.get(Customer, session.subject_id)
            if customer is None or customer.deleted_at is not None:
                raise Unauthorized(reason="customer account gone")
            return None
        staff = await uow.session.get(Staff, session.subject_id)
        if staff is None or not staff.can_log_in:
            self._revoke(session, now, RevokeReason.DISABLED)
            await uow.commit()
            raise Unauthorized(reason="staff account disabled")
        return staff.role