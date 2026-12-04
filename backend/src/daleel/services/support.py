"""الدعم الفني (batch S1): a plain chat between a customer and the team — no AI in it.

    customer   one thread, going on like a WhatsApp chat. "اتقرت" once anyone in the team opened it; "الفريق بيكتب…"
               while someone types; outside working hours (Sat-Thu 9 AM - 6 PM) the message still arrives and the page
               says when the team answers. Writing again after the team closed it opens it again.
    team       one shared inbox (staff and admins): nobody claims a thread, anyone replies. Three tabs —
               مستنية رد (the customer wrote last; "جديدة" when nobody in the team answered yet), اتردّ عليها, اتقفلت —
               the longest wait first.
    two at once  everyone sees who is typing in that thread; and a reply is refused (someone_replied, 409) when
               another team member replied after the last message this one saw — the screen shows that reply and asks
               "ابعت ردي برضه" (force) or drop it. So the customer never gets two answers by accident.
    email      when the team replies and the customer isn't on the page (and has no unread reply already): ONE fixed
               email "فريق دليل رد على رسالتك" — never the reply itself (a person typed it).

The customer sees a team member's first name only ("فريق دليل · نور"); the team sees full names.
"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from redis.asyncio import Redis
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.auth.contacts import Contact
from daleel.auth.email_templates import support_answered_email
from daleel.auth.ratelimit import FixedWindowLimiter
from daleel.auth.senders import MailTransport
from daleel.auth.sessions import Principal
from daleel.core.clock import Clock
from daleel.core.config import SupportSettings
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import Customer, Staff, SupportMessage, SupportThread
from daleel.db.session import Database
from daleel.domain.arabic_time import WEEKDAYS
from daleel.domain.enums import ContactKind, SupportAuthor, SupportStatus
from daleel.services.team import local_phone
from daleel.services.team_performance import duration_ar

log = get_logger(__name__)

PAGE = 200                               # the latest messages shown (a support chat stays short)
ON_PAGE_S = 60                           # the customer read the chat this recently: they're on the page, no email
PREVIEW = 90
DELETED_STAFF = "الفريق"

Tab = Literal["waiting", "answered", "closed"]
State = Literal["new", "waiting", "answered", "closed"]


class SomeoneReplied(Conflict):
    code = "someone_replied"
    default_message_ar = "حد تاني في الفريق لسه رد على العميل. شوف رده الأول."


# ------------------------------------------------------------------------------------------------------- input
class SupportIn(BaseModel):
    """Input: a customer's message."""
    body: str = Field(max_length=10_000)

    @field_validator("body")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("الرسالة فاضية.")
        return v


class ReplyIn(SupportIn):
    """Input: a team member's reply. seen_id: the newest message on their screen; force: send even though another
    team member replied after it (they saw that reply and chose to send theirs too)."""
    seen_id: int | None = None
    force: bool = False


# ------------------------------------------------------------------------------------------------------- output
class CustomerLine(BaseModel):
    """Output: one message as the customer sees it."""
    id: int
    mine: bool                                    # theirs (right) or the team's (left)
    text: str
    at: datetime
    who: str | None                               # the team member's first name ("نور"); None on theirs


class CustomerSupportOut(BaseModel):
    """Output of GET /support. `after` asked → only the newer messages (the page polls)."""
    messages: list[CustomerLine]
    team_seen_id: int | None                      # their messages up to this one show "اتقرت"
    team_typing: bool
    open_now: bool
    hours_ar: str                                 # "من السبت للخميس، من 9 الصبح لـ 6 المسا"
    closed: bool                                  # the team marked it solved (writing again opens it)


class UnreadOut(BaseModel):
    unread: int


class InboxRow(BaseModel):
    """Output: one thread in the team's inbox."""
    id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str
    preview: str                                  # the latest message, cut (the team's start with "الفريق: ")
    state: State
    last_staff: str | None                        # who in the team replied last (first name)
    at: datetime | None                           # the latest message
    waiting_ar: str | None                        # "6 دقايق" since the customer's first unanswered message


class InboxOut(BaseModel):
    """Output of GET /staff/support."""
    tab: Tab
    rows: list[InboxRow]
    counts: dict[Tab, int]


class StaffLine(BaseModel):
    """Output: one message as the team sees it."""
    id: int
    author: SupportAuthor
    text: str
    at: datetime
    staff_name: str | None                        # the team member's full name
    mine: bool


class SupportCustomer(BaseModel):
    id: uuid.UUID
    full_name: str
    phone: str | None
    email: str | None
    since: datetime                               # when they signed up


class ThreadOut(BaseModel):
    """Output of GET /staff/support/{id}. `after` asked → only the newer messages (the page polls)."""
    id: uuid.UUID
    customer: SupportCustomer
    state: State
    messages: list[StaffLine]
    last_id: int | None                           # the newest message (send it back as seen_id)
    typing: list[str]                             # OTHER team members typing now (first names)
    customer_seen_id: int | None                  # the team's replies up to this one were seen
    open_now: bool


# ------------------------------------------------------------------------------------------------------- helpers
def first_name(full_name: str | None) -> str:
    return full_name.split()[0] if full_name and full_name.split() else DELETED_STAFF


def state_of(t: SupportThread) -> State:
    if t.status is SupportStatus.CLOSED:
        return "closed"
    if t.last_from is SupportAuthor.STAFF:
        return "answered"
    return "waiting" if t.last_staff_id is not None else "new"


class SupportHours:
    """When the team answers (Cairo local time)."""

    def __init__(self, settings: SupportSettings, clock: Clock) -> None:
        self._s, self._clock = settings, clock

    def open_now(self) -> bool:
        now = self._clock.now_utc().astimezone(self._clock.tz)
        return now.weekday() not in self._s.closed_weekdays and self._s.open_hour <= now.hour < self._s.close_hour

    def label(self) -> str:
        """"من السبت للخميس، من 9 الصبح لـ 6 المسا" (the open days in a row, starting after the closed one)."""
        closed = set(self._s.closed_weekdays)
        start = (max(closed) + 1) % 7 if closed else 0
        days = [d % 7 for d in range(start, start + 7) if d % 7 not in closed]
        span = f"من {WEEKDAYS[days[0]]} لل{WEEKDAYS[days[-1]].removeprefix('ال')}" if len(days) < 7 else "كل يوم"
        return f"{span}، من {_hour(self._s.open_hour)} لـ {_hour(self._s.close_hour)}"


def _hour(h: int) -> str:
    part = "الصبح" if h < 12 else "الضهر" if h < 15 else "العصر" if h < 17 else "المسا"
    return f"{h % 12 or 12} {part}"


class Typing:
    """Who is typing in a thread, in Redis: a sorted set per thread, member "staff_id|first name", score = when."""

    def __init__(self, redis: Redis, namespace: str, ttl_s: int) -> None:
        self._redis, self._ns, self._ttl = redis, namespace, ttl_s

    def _key(self, thread_id: uuid.UUID) -> str:
        return f"{self._ns}:typing:{thread_id.hex}"

    async def mark(self, thread_id: uuid.UUID, staff_id: uuid.UUID, name: str) -> None:
        key = self._key(thread_id)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.zadd(key, {f"{staff_id}|{name}": time.time()})
            pipe.expire(key, self._ttl * 10)
            await pipe.execute()

    async def stop(self, thread_id: uuid.UUID, staff_id: uuid.UUID, name: str) -> None:
        await self._redis.zrem(self._key(thread_id), f"{staff_id}|{name}")

    async def who(self, thread_id: uuid.UUID, *, besides: uuid.UUID | None = None) -> list[str]:
        key = self._key(thread_id)
        now = time.time()
        await self._redis.zremrangebyscore(key, 0, now - self._ttl)
        members = await self._redis.zrange(key, 0, -1)
        names = []
        for raw in members:
            text = raw.decode() if isinstance(raw, bytes) else str(raw)
            staff, _, name = text.partition("|")
            if besides is None or staff != str(besides):
                names.append(name)
        return names


# ------------------------------------------------------------------------------------------------------- customer
class CustomerSupport:
    def __init__(self, db: Database, redis: Redis, clock: Clock, settings: SupportSettings, *,
                 namespace: str = "support") -> None:
        self._db, self._clock, self._s = db, clock, settings
        self._hours = SupportHours(settings, clock)
        self._typing = Typing(redis, namespace, settings.typing_ttl_s)
        self._limits = FixedWindowLimiter(redis, namespace)

    async def view(self, customer_id: uuid.UUID, after: int | None = None) -> CustomerSupportOut:
        """Their chat (the latest messages, or only those after `after`); opening it marks the team's replies read."""
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t = await s.scalar(select(SupportThread).where(SupportThread.customer_id == customer_id))
            lines: list[CustomerLine] = []
            if t is not None:
                rows = await _messages(s, t.id, after)
                lines = [CustomerLine(id=m.id, mine=m.author is SupportAuthor.CUSTOMER, text=m.body, at=m.created_at,
                                      who=None if m.author is SupportAuthor.CUSTOMER else first_name(name))
                         for m, name in rows]
                newest = await _newest(s, t.id)
                if newest is not None and (t.customer_seen_id or 0) < newest:
                    t.customer_seen_id = newest
                t.customer_read_at = now
                await s.commit()
        return CustomerSupportOut(
            messages=lines, team_seen_id=t.team_seen_id if t else None,
            team_typing=bool(t and await self._typing.who(t.id)), open_now=self._hours.open_now(),
            hours_ar=self._hours.label(), closed=bool(t and t.status is SupportStatus.CLOSED))

    async def send(self, customer_id: uuid.UUID, body: SupportIn) -> CustomerLine:
        """Their message (the thread is made on the first one; a closed one opens again)."""
        if len(body.body) > self._s.max_chars:
            raise ValidationFailed(f"الرسالة طويلة أوي، ممكن تختصرها في أقل من {self._s.max_chars} حرف؟")
        await self._limits.hit(f"customer:{customer_id}", self._s.per_customer, self._s.per_customer_window_s)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t = await s.scalar(select(SupportThread).where(SupportThread.customer_id == customer_id)
                               .with_for_update())
            if t is None:
                t = SupportThread(customer_id=customer_id, created_at=now)
                s.add(t)
                await s.flush()
            if t.status is SupportStatus.CLOSED:
                t.status, t.closed_at, t.closed_by_id = SupportStatus.OPEN, None, None
            if t.last_from is not SupportAuthor.CUSTOMER or t.waiting_since is None:
                t.waiting_since = now
            t.last_from, t.last_message_at, t.customer_read_at = SupportAuthor.CUSTOMER, now, now
            m = SupportMessage(thread_id=t.id, author=SupportAuthor.CUSTOMER, body=body.body, created_at=now)
            s.add(m)
            await s.commit()
            log.info("support_message", thread=str(t.id), author="customer")
            return CustomerLine(id=m.id, mine=True, text=m.body, at=m.created_at, who=None)

    async def unread(self, customer_id: uuid.UUID) -> UnreadOut:
        """How many of the team's replies they haven't seen (the dot on "الدعم الفني" in the header)."""
        async with self._db.session() as s:
            t = await s.scalar(select(SupportThread).where(SupportThread.customer_id == customer_id))
            if t is None:
                return UnreadOut(unread=0)
            return UnreadOut(unread=await _unseen(s, t))


# ------------------------------------------------------------------------------------------------------- team
class SupportDesk:
    def __init__(self, db: Database, redis: Redis, clock: Clock, settings: SupportSettings, mail: MailTransport,
                 site_url: str, *, namespace: str = "support") -> None:
        self._db, self._clock, self._s = db, clock, settings
        self._mail, self._site_url = mail, site_url
        self._hours = SupportHours(settings, clock)
        self._typing = Typing(redis, namespace, settings.typing_ttl_s)

    async def inbox(self, tab: Tab) -> InboxOut:
        now = self._clock.now_utc()
        open_ = SupportThread.status == SupportStatus.OPEN
        where: dict[Tab, tuple[Any, ...]] = {"waiting": (open_, SupportThread.last_from == SupportAuthor.CUSTOMER),
                 "answered": (open_, SupportThread.last_from == SupportAuthor.STAFF),
                 "closed": (SupportThread.status == SupportStatus.CLOSED,)}
        order = {"waiting": SupportThread.waiting_since.asc(), "answered": SupportThread.last_message_at.desc(),
                 "closed": SupportThread.closed_at.desc()}
        async with self._db.session() as s:
            counts: dict[Tab, int] = {}
            for name, conditions in where.items():
                counts[name] = int(await s.scalar(select(func.count()).select_from(SupportThread)
                                                  .where(*conditions)) or 0)
            threads = (await s.execute(
                select(SupportThread, Customer.full_name, Staff.full_name)
                .join(Customer, Customer.id == SupportThread.customer_id)
                .outerjoin(Staff, Staff.id == SupportThread.last_staff_id)
                .where(*where[tab]).order_by(order[tab]).limit(100))).all()
            latest = await self._latest(s, [t.id for t, _, _ in threads])
        rows = []
        for t, customer_name, staff_name in threads:
            last = latest.get(t.id)
            preview = "" if last is None else (("الفريق: " if last.author is SupportAuthor.STAFF else "") + last.body)
            preview = " ".join(preview.split())
            waiting = (duration_ar((now - t.waiting_since).total_seconds() / 60)
                       if tab == "waiting" and t.waiting_since else None)
            rows.append(InboxRow(id=t.id, customer_id=t.customer_id, customer_name=customer_name,
                                 preview=preview if len(preview) <= PREVIEW else preview[:PREVIEW - 1] + "…",
                                 state=state_of(t), last_staff=first_name(staff_name) if t.last_staff_id else None,
                                 at=t.last_message_at, waiting_ar=waiting))
        return InboxOut(tab=tab, rows=rows, counts=counts)

    async def waiting(self) -> int:
        """Threads waiting for the team (the number on "الدعم الفني" in the menu)."""
        async with self._db.session() as s:
            return int(await s.scalar(select(func.count()).select_from(SupportThread).where(
                SupportThread.status == SupportStatus.OPEN, SupportThread.last_from == SupportAuthor.CUSTOMER)) or 0)

    async def thread(self, me: Principal, thread_id: uuid.UUID, after: int | None = None) -> ThreadOut:
        """One chat (all of it, or only what came after `after`); opening it = the team read the customer's messages."""
        async with self._db.session() as s:
            t, c = await self._get(s, thread_id)
            rows = await _messages(s, t.id, after)
            last_id = await _newest(s, t.id)
            if last_id is not None and (t.team_seen_id or 0) < last_id:
                t.team_seen_id = last_id
            await s.commit()
        return ThreadOut(
            id=t.id, state=state_of(t), last_id=last_id, customer_seen_id=t.customer_seen_id,
            customer=SupportCustomer(id=c.id, full_name=c.full_name, phone=local_phone(c.phone_e164),
                                     email=c.verified_email, since=c.created_at),
            messages=[StaffLine(id=m.id, author=m.author, text=m.body, at=m.created_at,
                                staff_name=(name or DELETED_STAFF) if m.author is SupportAuthor.STAFF else None,
                                mine=m.staff_id == me.subject_id) for m, name in rows],
            typing=await self._typing.who(t.id, besides=me.subject_id), open_now=self._hours.open_now())

    async def reply(self, me: Principal, thread_id: uuid.UUID, body: ReplyIn) -> tuple[StaffLine, str | None]:
        """Their reply → (the message, the address to tell by email or None). SomeoneReplied when another team
        member replied after `seen_id` (unless force)."""
        if len(body.body) > self._s.max_chars:
            raise ValidationFailed(f"الرسالة طويلة أوي، ممكن تختصرها في أقل من {self._s.max_chars} حرف؟")
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t = await s.scalar(select(SupportThread).where(SupportThread.id == thread_id).with_for_update())
            if t is None:
                raise NotFound("المحادثة دي مش موجودة.")
            c = await s.get(Customer, t.customer_id)
            if c is None or c.deleted_at is not None:
                raise NotFound("المحادثة دي مش موجودة.")
            if not body.force:
                newer = select(SupportMessage.id, Staff.full_name).outerjoin(
                    Staff, Staff.id == SupportMessage.staff_id).where(
                    SupportMessage.thread_id == t.id, SupportMessage.author == SupportAuthor.STAFF,
                    SupportMessage.staff_id != me.subject_id)
                if body.seen_id is not None:
                    newer = newer.where(SupportMessage.id > body.seen_id)
                found = (await s.execute(newer.order_by(SupportMessage.id.desc()).limit(1))).first()
                if found is not None and (body.seen_id is not None or t.last_from is SupportAuthor.STAFF):
                    who = first_name(found[1])
                    raise SomeoneReplied(f"{who} لسه باعت رد للعميل وانت بتكتب. شوف رده الأول.")
            unread_before = await _unseen(s, t)
            on_page = t.customer_read_at is not None and now - t.customer_read_at < timedelta(seconds=ON_PAGE_S)
            m = SupportMessage(thread_id=t.id, author=SupportAuthor.STAFF, staff_id=me.subject_id, body=body.body,
                               created_at=now)
            s.add(m)
            await s.flush()
            t.status, t.closed_at, t.closed_by_id = SupportStatus.OPEN, None, None
            t.last_from, t.last_message_at, t.waiting_since = SupportAuthor.STAFF, now, None
            t.last_staff_id, t.team_seen_id = me.subject_id, m.id
            name = await s.scalar(select(Staff.full_name).where(Staff.id == me.subject_id))
            await s.commit()
        await self._typing.stop(thread_id, me.subject_id, first_name(name))
        log.info("support_message", thread=str(thread_id), author="staff")
        tell = c.verified_email if not on_page and not unread_before else None
        return StaffLine(id=m.id, author=SupportAuthor.STAFF, text=m.body, at=m.created_at,
                         staff_name=name or DELETED_STAFF, mine=True), tell

    async def notify(self, to: str | None) -> None:
        """The fixed "فريق دليل رد على رسالتك" email (a background task; a failure is logged)."""
        if not to:
            return
        try:
            await self._mail.deliver(Contact(ContactKind.EMAIL, to), support_answered_email(self._site_url),
                                     "support_answered")
        except Exception:
            log.exception("support_email_failed")

    async def typing(self, me: Principal, thread_id: uuid.UUID) -> None:
        async with self._db.session() as s:
            await self._get(s, thread_id)
            name = await s.scalar(select(Staff.full_name).where(Staff.id == me.subject_id))
        await self._typing.mark(thread_id, me.subject_id, first_name(name))

    async def close(self, me: Principal, thread_id: uuid.UUID) -> ThreadOut:
        """Solved: it moves to "اتقفلت" (the customer writing again opens it)."""
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t, _ = await self._get(s, thread_id)
            if t.status is not SupportStatus.CLOSED:
                t.status, t.closed_at, t.closed_by_id = SupportStatus.CLOSED, now, me.subject_id
                t.waiting_since = None
                await s.commit()
        return await self.thread(me, thread_id)

    async def _get(self, s: AsyncSession, thread_id: uuid.UUID) -> tuple[SupportThread, Customer]:
        row = (await s.execute(select(SupportThread, Customer).join(Customer, Customer.id == SupportThread.customer_id)
                               .where(SupportThread.id == thread_id))).first()
        if row is None or row[1].deleted_at is not None:
            raise NotFound("المحادثة دي مش موجودة.")
        return row[0], row[1]

    @staticmethod
    async def _latest(s: AsyncSession, thread_ids: list[uuid.UUID]) -> dict[uuid.UUID, SupportMessage]:
        if not thread_ids:
            return {}
        newest = (select(SupportMessage.thread_id, func.max(SupportMessage.id).label("id"))
                  .where(SupportMessage.thread_id.in_(thread_ids)).group_by(SupportMessage.thread_id).subquery())
        rows = await s.scalars(select(SupportMessage).join(newest, newest.c.id == SupportMessage.id))
        return {m.thread_id: m for m in rows}


async def _messages(s: AsyncSession, thread_id: uuid.UUID,
                    after: int | None) -> list[tuple[SupportMessage, str | None]]:
    """The thread's messages with the team member's full name: only those after `after`, else the latest PAGE."""
    stmt = (select(SupportMessage, Staff.full_name).outerjoin(Staff, Staff.id == SupportMessage.staff_id)
            .where(SupportMessage.thread_id == thread_id))
    if after is not None:
        rows = (await s.execute(stmt.where(SupportMessage.id > after).order_by(SupportMessage.id))).all()
    else:
        rows = list(reversed((await s.execute(stmt.order_by(SupportMessage.id.desc()).limit(PAGE))).all()))
    return [(m, name) for m, name in rows]


async def _newest(s: AsyncSession, thread_id: uuid.UUID) -> int | None:
    return await s.scalar(select(func.max(SupportMessage.id)).where(SupportMessage.thread_id == thread_id))


async def _unseen(s: AsyncSession, t: SupportThread) -> int:
    """The team's replies the customer hasn't seen."""
    return int(await s.scalar(select(func.count()).select_from(SupportMessage).where(
        SupportMessage.thread_id == t.id, SupportMessage.author == SupportAuthor.STAFF,
        SupportMessage.id > (t.customer_seen_id or 0))) or 0)


async def erase_support(s: AsyncSession, customer_id: uuid.UUID) -> int:
    """The erased customer's support chat goes (its messages with it). Returns how many threads (0 or 1)."""
    result = await s.execute(delete(SupportThread).where(SupportThread.customer_id == customer_id))
    return int(result.rowcount or 0)   # type: ignore[attr-defined]
