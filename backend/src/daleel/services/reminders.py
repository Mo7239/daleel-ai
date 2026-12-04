"""A team member's own reminders ("تذكيراتي", batch S3): "كلم أحمد بكرة 4 العصر يأكد الخصم".

    adding        a time and a short note, usually about a customer (from their page), or on its own
    the agenda    what is late, what is today, the next 7 days — on the dashboard's first page, a number in the menu
    the calendar  a month at a time, a dot on every day that has something
    postponing    as many times as the customer asks: each move is kept (from, to, when) and counted, so the page
                  can say "اتأجلت 3 مرات"
    done / drop   "خلصت" (the customer page then offers the next one) or "مبقتش محتاجها"

Reminders are personal: only their owner sees them in the agenda and the calendar, changes or closes them. A
customer's page shows the open ones every colleague set for that customer (who, when, what).
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.auth.sessions import Principal
from daleel.core.clock import Clock
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.db.models import Customer, Lead, Reminder, Staff
from daleel.db.session import Database
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import ReminderStatus
from daleel.services.leads import ProjectDirectory, ensure_lead

AGENDA_DAYS = 7
MAX_AHEAD = timedelta(days=366)


class ReminderIn(BaseModel):
    """Input: a new reminder. `due_at` is Cairo time (the form's date + hour)."""
    due_at: datetime
    note: str = Field(min_length=2, max_length=300)
    customer_id: uuid.UUID | None = None


class PostponeIn(BaseModel):
    """Input: move it to another time (any number of times)."""
    due_at: datetime


class ReminderOut(BaseModel):
    id: uuid.UUID
    due_at: datetime                     # Cairo local
    due_ar: str                          # "الخميس 26 نوفمبر الساعة 4 العصر"
    note: str
    customer_id: uuid.UUID | None
    customer_name: str | None
    status: ReminderStatus
    postponed: int                       # how many times it was moved
    overdue: bool
    mine: bool
    owner: str                           # who set it


class AgendaOut(BaseModel):
    """Output: the dashboard's "متابعاتك" — late, today, the next 7 days."""
    late: list[ReminderOut]
    today: list[ReminderOut]
    soon: list[ReminderOut]
    due_now: int                         # late + today (the menu badge)


class MonthOut(BaseModel):
    """Output: the calendar — one month of the member's open (and done) reminders."""
    month: date                          # the 1st
    reminders: list[ReminderOut]


class Reminders:
    def __init__(self, db: Database, clock: Clock, projects: ProjectDirectory) -> None:
        self._db = db
        self._clock = clock
        self._projects = projects

    # -------------------------------------------------------------------------------------------- reading
    async def agenda(self, me: Principal) -> AgendaOut:
        today = self._clock.today_local()
        start, end = self.day_start(today), self.day_start(today + timedelta(days=1))
        horizon = self.day_start(today + timedelta(days=AGENDA_DAYS + 1))
        rows = await self._rows(select(Reminder).where(Reminder.staff_id == me.subject_id,
                                                       Reminder.status == ReminderStatus.OPEN,
                                                       Reminder.due_at < horizon), me)
        late = [r for r in rows if self._utc(r.due_at) < start]
        now = [r for r in rows if start <= self._utc(r.due_at) < end]
        soon = [r for r in rows if self._utc(r.due_at) >= end]
        return AgendaOut(late=late, today=now, soon=soon, due_now=len(late) + len(now))

    async def month(self, me: Principal, month: date) -> MonthOut:
        first = month.replace(day=1)
        nxt = (first + timedelta(days=32)).replace(day=1)
        rows = await self._rows(select(Reminder).where(Reminder.staff_id == me.subject_id,
                                                       Reminder.status != ReminderStatus.CANCELLED,
                                                       Reminder.due_at >= self.day_start(first),
                                                       Reminder.due_at < self.day_start(nxt)), me)
        return MonthOut(month=first, reminders=rows)

    async def for_lead(self, me: Principal, lead_id: uuid.UUID) -> list[ReminderOut]:
        """Every colleague's open reminders about one customer (their page)."""
        return await self._rows(select(Reminder).where(Reminder.lead_id == lead_id,
                                                       Reminder.status == ReminderStatus.OPEN), me)

    # -------------------------------------------------------------------------------------------- changing
    async def add(self, me: Principal, body: ReminderIn) -> ReminderOut:
        due = self._check(body.due_at)
        now = self._clock.now_utc()
        lead_id = await self._lead_of(body.customer_id) if body.customer_id else None
        async with self._db.session() as s:
            reminder = Reminder(staff_id=me.subject_id, lead_id=lead_id, due_at=due, note=body.note.strip(),
                                status=ReminderStatus.OPEN, postponed=0, created_at=now)
            s.add(reminder)
            await s.commit()
            rid = reminder.id
        return await self._one(me, rid)

    async def postpone(self, me: Principal, reminder_id: uuid.UUID, to: datetime) -> ReminderOut:
        due = self._check(to)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            r = await self._mine(s, me, reminder_id)
            moved = {"from": r.due_at.isoformat(), "to": due.isoformat(), "at": now.isoformat()}
            r.history = [*(r.history or []), moved]
            r.due_at, r.postponed = due, r.postponed + 1
            await s.commit()
        return await self._one(me, reminder_id)

    async def close(self, me: Principal, reminder_id: uuid.UUID, *, done: bool) -> ReminderOut:
        async with self._db.session() as s:
            r = await self._mine(s, me, reminder_id)
            r.status = ReminderStatus.DONE if done else ReminderStatus.CANCELLED
            r.done_at = self._clock.now_utc()
            await s.commit()
        return await self._one(me, reminder_id)

    # -------------------------------------------------------------------------------------------- helpers
    def _check(self, due: datetime) -> datetime:
        """Cairo time in, UTC out. Not in the past (a minute of slack), not more than a year ahead."""
        local = due if due.tzinfo else due.replace(tzinfo=self._clock.tz)
        utc = local.astimezone(self._clock.now_utc().tzinfo)
        now = self._clock.now_utc()
        if utc < now - timedelta(minutes=1):
            raise ValidationFailed("الميعاد ده عدّى. اختار ميعاد جاي.")
        if utc > now + MAX_AHEAD:
            raise ValidationFailed("اختار ميعاد خلال السنة الجاية.")
        return utc

    def day_start(self, day: date) -> datetime:
        """The UTC moment a Cairo calendar day starts."""
        return datetime.combine(day, time(0), tzinfo=self._clock.tz).astimezone(self._clock.now_utc().tzinfo)

    def _utc(self, local: datetime) -> datetime:
        return local.astimezone(self._clock.now_utc().tzinfo)

    async def _lead_of(self, customer_id: uuid.UUID) -> uuid.UUID:
        """The customer's lead (made if they never chatted yet). Real customers only."""
        async with self._db.session() as s:
            real = await s.scalar(select(Customer.id).where(Customer.id == customer_id, Customer.is_guest.is_(False),
                                                            Customer.is_synthetic.is_(False),
                                                            Customer.deleted_at.is_(None)))
        if real is None:
            raise NotFound("العميل ده مش موجود.")
        return await ensure_lead(self._db, customer_id, await self._projects.project_id())

    @staticmethod
    async def _mine(s: AsyncSession, me: Principal, reminder_id: uuid.UUID) -> Reminder:
        r = await s.scalar(select(Reminder).where(Reminder.id == reminder_id).with_for_update())
        if r is None or r.staff_id != me.subject_id:
            raise NotFound("التذكير ده مش موجود.")
        if r.status is not ReminderStatus.OPEN:
            raise Conflict("التذكير ده اتقفل.")
        return r

    async def _one(self, me: Principal, reminder_id: uuid.UUID) -> ReminderOut:
        [out] = await self._rows(select(Reminder).where(Reminder.id == reminder_id), me)
        return out

    async def _rows(self, stmt: Select[Reminder], me: Principal) -> list[ReminderOut]:
        query = (stmt.add_columns(Customer.id, Customer.full_name, Staff.full_name)
                 .outerjoin(Lead, Reminder.lead_id == Lead.id).outerjoin(Customer, Lead.customer_id == Customer.id)
                 .join(Staff, Reminder.staff_id == Staff.id).order_by(Reminder.due_at))
        now = self._clock.now_utc()
        tz = self._clock.tz
        async with self._db.session() as s:
            rows = (await s.execute(query)).all()
        return [ReminderOut(id=r.id, due_at=r.due_at.astimezone(tz), due_ar=when_label(r.due_at.astimezone(tz)),
                            note=r.note, customer_id=cid, customer_name=cname, status=r.status,
                            postponed=r.postponed, overdue=r.status is ReminderStatus.OPEN and r.due_at < now,
                            mine=r.staff_id == me.subject_id, owner=owner)
                for r, cid, cname, owner in rows]
