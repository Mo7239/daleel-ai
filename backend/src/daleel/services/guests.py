"""Guests: a visitor's ONE chat message before signing up, and moving it to their account afterwards.

    first message ─ captcha ─ 3 new guests / IP / day ─ a guest customer row + a random key (the browser cookie)
                  ─ take_turn: one turn per guest (Redis SET NX), and 300 guest turns an hour for everyone together
    signs up / logs in ─ claim(key) ─ the guest's conversation, preferences and units move to the real account,
                                      the guest row is deleted (everything else of it cascades)

Why a real customer row: the agent and the MCP tools always work for a customer id taken from a signed token.
A guest is one more customer (no name, no contact, no password that can match), so there is no anonymous code
path to secure. The tools that act in the real world refuse guests (`members_only` in mcp_servers/auth.py).

The key is 32 random bytes; only its sha256 is stored, so a database leak can't be replayed as a cookie.
A guest who never signs up is deleted after 7 days (`purge`, run by scripts/purge_guests.py).
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import timedelta

from redis.asyncio import Redis
from sqlalchemy import delete, select, update

from daleel.auth.captcha import CaptchaVerifier
from daleel.auth.ratelimit import FixedWindowLimiter
from daleel.core.clock import Clock
from daleel.core.errors import Forbidden, RateLimited
from daleel.core.logging import get_logger
from daleel.db.models import Activity, Conversation, Customer, InteractionEvent, Lead, LeadPreference, LeadUnit
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.services.leads import ensure_lead

log = get_logger(__name__)

GUEST_DAYS = 7                          # the cookie, the claim and the row all live this long
NEW_PER_IP = (3, 86_400)                # 3 new guests a day from one IP (a family or an office behind one router)
TURNS_PER_HOUR = (300, 3_600)           # all guests together: a cap on what visitors can spend on the model
NO_PASSWORD = "!guest"                  # not an argon2 hash: no password can ever match it


class SignUpRequired(Forbidden):
    """The guest used their message (or guests are capped right now): the page shows "اعمل حساب"."""
    code = "sign_up_required"
    default_message_ar = "علشان تكمّل مع دليل اعمل حساب مجاني في دقيقة، والمحادثة دي هتتنقل لحسابك."


BUSY_AR = "دليل عليه ضغط من الزوار دلوقتي. اعمل حساب مجاني في دقيقة وكمّل معاه على طول."


@dataclass(frozen=True, slots=True)
class GuestPass:
    """Output of admit(): the guest, and the key to set as the cookie when the guest is new (None = keep it)."""
    customer_id: uuid.UUID
    new_key: str | None = field(default=None, repr=False)        # a secret: never logged


class GuestPasses:
    def __init__(self, db: Database, redis: Redis, clock: Clock, captcha: CaptchaVerifier, *,
                 namespace: str = "guests") -> None:
        self._db = db
        self._redis = redis
        self._clock = clock
        self._captcha = captcha
        self._ns = namespace
        self._limits = FixedWindowLimiter(redis, namespace)

    # ------------------------------------------------------------------------------------------------ the guest
    async def find(self, key: str | None) -> uuid.UUID | None:
        """Input: the cookie's key (or None). Output: its guest, while still a guest and younger than 7 days."""
        if not key or len(key) > 100:
            return None
        oldest = self._clock.now_utc() - timedelta(days=GUEST_DAYS)
        async with self._db.session() as s:
            return await s.scalar(select(Customer.id).where(
                Customer.guest_key_hash == _hash(key), Customer.is_guest.is_(True),
                Customer.created_at >= oldest, Customer.deleted_at.is_(None)))

    async def admit(self, key: str | None, ip: str | None, captcha_token: str | None) -> GuestPass:
        """The guest this cookie names, or a new one (after the captcha and the per-IP limit)."""
        existing = await self.find(key)
        if existing is not None:
            return GuestPass(existing)
        await self._captcha.verify(captcha_token, ip)
        if ip:
            await self._limits.hit(f"new:{ip}", *NEW_PER_IP)
        new_key = secrets.token_urlsafe(32)
        guest = Customer(full_name="", first_name="", password_hash=NO_PASSWORD, is_guest=True,
                         guest_key_hash=_hash(new_key))
        async with UnitOfWork(self._db) as uow:
            uow.session.add(guest)
            await uow.commit()
        log.info("guest_created", customer_id=str(guest.id))
        return GuestPass(guest.id, new_key)

    async def take_turn(self, guest_id: uuid.UUID) -> None:
        """Count the guest's one turn. A second one → SignUpRequired; too many guests this hour → SignUpRequired."""
        first = await self._redis.set(self._turn_key(guest_id), "1", nx=True, ex=GUEST_DAYS * 86_400)
        if not first:
            raise SignUpRequired(reason="guest already used the message")
        try:
            await self._limits.hit("turns", *TURNS_PER_HOUR)
        except RateLimited:
            await self.give_back(guest_id)
            log.warning("guest_turns_capped")
            raise SignUpRequired(BUSY_AR, reason="guest turns capped") from None

    async def give_back(self, guest_id: uuid.UUID) -> None:
        """The message was refused before the agent ran (empty, too long...): the guest keeps their turn."""
        await self._redis.delete(self._turn_key(guest_id))

    async def conversation(self, guest_id: uuid.UUID) -> uuid.UUID | None:
        """The guest's conversation (the newest, there is normally one)."""
        async with self._db.session() as s:
            return await s.scalar(select(Conversation.id).join(Lead, Conversation.lead_id == Lead.id)
                                  .where(Lead.customer_id == guest_id)
                                  .order_by(Conversation.created_at.desc()).limit(1))

    # ------------------------------------------------------------------------------------------------ signing up
    async def claim(self, key: str | None, customer_id: uuid.UUID) -> uuid.UUID | None:
        """Move the guest this key names to the signed-in customer. Output: the moved conversation (None when there
        was no guest: no cookie, expired, already claimed). What the customer already has wins over the guest's
        (a preference they saved, feedback on a unit); the guest's conversation, timeline and events move as is."""
        guest_id = await self.find(key)
        if guest_id is None or guest_id == customer_id:
            return None
        async with self._db.session() as s:
            projects = list((await s.scalars(select(Lead.project_id).where(Lead.customer_id == guest_id))).all())
        targets = {p: await ensure_lead(self._db, customer_id, p) for p in projects}    # outside the lock
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            locked = await s.scalar(select(Customer.id).where(Customer.id == guest_id, Customer.is_guest.is_(True))
                                    .with_for_update())
            if locked is None:                                  # another tab claimed it a moment ago
                return None
            guest_leads = {row.project_id: row.id for row in
                           (await s.execute(select(Lead.id, Lead.project_id).where(Lead.customer_id == guest_id)))}
            moved = await s.scalar(select(Conversation.id).where(Conversation.lead_id.in_(guest_leads.values()))
                                   .order_by(Conversation.created_at.desc()).limit(1)) if guest_leads else None
            for project_id, guest_lead in guest_leads.items():
                target = targets.get(project_id)
                if target is None:                              # a lead born after we looked: nothing in it yet
                    continue
                await s.execute(update(Conversation).where(Conversation.lead_id == guest_lead)
                                .values(lead_id=target))
                await s.execute(update(Activity).where(Activity.lead_id == guest_lead).values(lead_id=target))
                await self._merge_preferences(uow, guest_lead, target)
                await self._merge_units(uow, guest_lead, target)
            await s.execute(update(InteractionEvent).where(InteractionEvent.customer_id == guest_id)
                            .values(customer_id=customer_id))
            await s.execute(delete(Customer).where(Customer.id == guest_id))   # its leads etc. cascade
            await uow.commit()
        await self.give_back(guest_id)
        log.info("guest_claimed", guest_id=str(guest_id), customer_id=str(customer_id),
                 conversation_id=str(moved) if moved else None)
        return moved

    @staticmethod
    async def _merge_preferences(uow: UnitOfWork, guest_lead: uuid.UUID, target: uuid.UUID) -> None:
        s = uow.session
        have = set((await s.scalars(select(LeadPreference.field).where(LeadPreference.lead_id == target))).all())
        for p in (await s.scalars(select(LeadPreference).where(LeadPreference.lead_id == guest_lead))).all():
            if p.field not in have:
                s.add(LeadPreference(lead_id=target, field=p.field, value=p.value, value_text_ar=p.value_text_ar,
                                     status=p.status, set_at_turn=p.set_at_turn, updated_at=p.updated_at))
        await s.flush()

    @staticmethod
    async def _merge_units(uow: UnitOfWork, guest_lead: uuid.UUID, target: uuid.UUID) -> None:
        s = uow.session
        have = set((await s.scalars(select(LeadUnit.unit_id).where(LeadUnit.lead_id == target))).all())
        for u in (await s.scalars(select(LeadUnit).where(LeadUnit.lead_id == guest_lead))).all():
            if u.unit_id not in have:
                s.add(LeadUnit(lead_id=target, unit_id=u.unit_id, feedback=u.feedback, reason=u.reason,
                               first_shown_at=u.first_shown_at, updated_at=u.updated_at))
        await s.flush()

    # ------------------------------------------------------------------------------------------------ cleanup
    async def purge(self) -> int:
        """Delete guests older than 7 days who never signed up. Output: how many."""
        oldest = self._clock.now_utc() - timedelta(days=GUEST_DAYS)
        async with UnitOfWork(self._db) as uow:
            result = await uow.session.execute(
                delete(Customer).where(Customer.is_guest.is_(True), Customer.created_at < oldest))
            await uow.commit()
        count = int(getattr(result, "rowcount", 0) or 0)
        log.info("guests_purged", count=count)
        return count

    def _turn_key(self, guest_id: uuid.UUID) -> str:
        return f"{self._ns}:turn:{guest_id}"


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()
