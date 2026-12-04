"""The team dashboard's "العروض" (batch S6): an offer on some units, sent to the customers who agreed to it.

    an offer        some units, a kind (خصم لفترة · وحدات جديدة · السعر نزل · نظام سداد — each with its own fixed
                    email: nothing typed by the team ever goes in one), a discount for "خصم لفترة" with its last day,
                    and who gets it: everyone who agreed to marketing messages, those who saved one of its units, or
                    those looking for the same type within the price
    the list        before sending, every customer it will go to, by name: who was sent an offer in the last 3 days
                    is marked, and anyone can be taken off with one click (the rest are kept)
    who decides     a staff member's offer waits for any admin; an admin's own is sent once they confirm the review
    live            the discount lowers the price on the site, in the chat and in the payment plans until its last
                    day (then the price is back by itself); an admin may stop it early. One live offer per unit
    sending         by the channel each customer chose: email now; WhatsApp / SMS are kept as "waiting for the
                    channel" until it works. Consent is checked again at sending time. Each email has a click link
                    (counted, then the unit page) and a one-click way to stop offers
"""
from __future__ import annotations

import math
import secrets
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.auth.contacts import Contact
from daleel.auth.email_templates import OfferUnitLine, offer_email
from daleel.auth.senders import MailTransport
from daleel.auth.sessions import Principal
from daleel.core.clock import Clock
from daleel.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from daleel.core.ids import public_code
from daleel.core.logging import get_logger
from daleel.db.models import (
    Activity,
    AuditLog,
    Customer,
    Favorite,
    Lead,
    LeadPreference,
    Offer,
    OfferRecipient,
    OfferUnit,
    PaymentPlan,
    Staff,
    Unit,
    UnitMedia,
)
from daleel.db.session import Database
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import (
    ActivityKind,
    ActorType,
    ContactKind,
    MediaKind,
    NotifyChannel,
    OfferAudience,
    OfferDelivery,
    OfferKind,
    OfferStatus,
    PreferenceField,
    PreferenceStatus,
    StaffRole,
    UnitStatus,
)
from daleel.domain.pricing import QuoteStatus
from daleel.services.media import CARD, MediaStore
from daleel.services.price_desk import day_ar
from daleel.services.pricing import PricingService, live_offers, offer_price

log = get_logger(__name__)

PAGE_SIZE = 25
RECENT_DAYS = 3
BIG_DISCOUNT_PCT = 10
MAX_UNITS = 60
KIND_AR = {OfferKind.DISCOUNT: "خصم لفترة", OfferKind.NEW_UNITS: "وحدات جديدة", OfferKind.PRICE_DROP: "السعر نزل",
           OfferKind.PAYMENT_PLAN: "نظام سداد"}
AUDIENCE_AR = {OfferAudience.ALL: "كل العملاء الموافقين على الرسايل",
               OfferAudience.FAVORITES: "اللي حافظين الوحدات دي",
               OfferAudience.MATCHING: "اللي بيدوّروا على نفس النوع والميزانية"}
STATUS_AR = {OfferStatus.PENDING: "مستني موافقة", OfferStatus.LIVE: "شغال", OfferStatus.REJECTED: "اترفض",
             OfferStatus.CANCELLED: "اتلغى", OfferStatus.STOPPED: "اتوقف"}
CHANNEL_AR = {NotifyChannel.EMAIL: "إيميل", NotifyChannel.SMS: "SMS", NotifyChannel.WHATSAPP: "واتساب"}
_KNOWN = (PreferenceStatus.STATED, PreferenceStatus.INFERRED)

OffersTab = Literal["live", "pending", "done"]


# ------------------------------------------------------------------------------------------------------- input
class OfferDraft(BaseModel):
    """Input: an offer. `discount_pct` only for DISCOUNT (and then `ends_on` too); `plan_code` for PAYMENT_PLAN.
    `removed`: customers taken off the list. `confirmed`: an admin saw the final review."""
    kind: OfferKind
    title: str = Field(min_length=3, max_length=120)
    unit_codes: list[str] = Field(min_length=1, max_length=MAX_UNITS)
    discount_pct: Decimal | None = Field(default=None, gt=0, lt=100, decimal_places=2)
    plan_code: str | None = Field(default=None, max_length=40)
    starts_on: date | None = None
    ends_on: date | None = None
    audience: OfferAudience = OfferAudience.ALL
    removed: list[uuid.UUID] = Field(default_factory=list, max_length=5000)
    confirmed: bool = False

    @model_validator(mode="after")
    def _shape(self) -> OfferDraft:
        self.unit_codes = list(dict.fromkeys(c.strip().upper() for c in self.unit_codes))
        if self.kind is OfferKind.DISCOUNT:
            if self.discount_pct is None:
                raise ValueError("اكتب نسبة الخصم.")
            if self.ends_on is None:
                raise ValueError("الخصم لازم يكون ليه ميعاد نهاية.")
        else:
            self.discount_pct = None
        if self.kind is OfferKind.PAYMENT_PLAN and not self.plan_code:
            raise ValueError("اختار نظام السداد.")
        if self.kind is not OfferKind.PAYMENT_PLAN:
            self.plan_code = None
        return self


class NoteIn(BaseModel):
    note: str = Field(min_length=3, max_length=300)


# ------------------------------------------------------------------------------------------------------- output
class OfferLine(BaseModel):
    code: str
    type_ar: str
    price: int | None                  # today, without this offer
    offer_price: int | None            # with it (a discount)
    price_ar: str
    offer_price_ar: str | None
    problem: str | None                # blocks the offer ("عليها عرض شغال OF-7HM9")


class Recipient(BaseModel):
    id: uuid.UUID
    name: str
    channel: NotifyChannel
    channel_ar: str
    goes_now: bool                     # email now; WhatsApp / SMS wait for their channel
    recent_ar: str | None              # "اتبعتله عرض من يومين" (the last 3 days)
    removed: bool


class OfferReview(BaseModel):
    """Output: everything an offer will do, before it is sent (or, for an admin, sent at once)."""
    kind: OfferKind
    kind_ar: str
    title: str
    audience: OfferAudience
    audience_ar: str
    lines: list[OfferLine]
    starts_ar: str
    ends_ar: str | None
    discount_ar: str | None            # "5%"
    plan_ar: str | None
    recipients: list[Recipient]
    counts: dict[str, int]             # all (not removed), email, waiting, recent, removed
    audience_sizes: dict[str, int]     # each audience choice's size, to compare
    email_subject: str
    email_html: str                    # the email exactly as the first recipient would get it
    goes_live_now: bool
    problems: list[str]
    warnings: list[str]


class OfferRow(BaseModel):
    code: str
    title: str
    kind_ar: str
    status: OfferStatus
    status_ar: str                     # "شغال" · "خلص" (its day passed) · "مستني موافقة" …
    summary_ar: str                    # "خصم 5% · 6 وحدات · لحد 31 ديسمبر 2026"
    reach_ar: str                      # "اتبعت لـ 41 عميل" · "هيتبعت لـ 63 عميل"
    created_ar: str


class OffersOut(BaseModel):
    rows: list[OfferRow]
    total: int
    page: int
    pages: int
    pending: int


class OfferOut(BaseModel):
    code: str
    title: str
    kind: OfferKind
    kind_ar: str
    status: OfferStatus
    status_ar: str
    summary_ar: str
    audience_ar: str
    starts_ar: str
    ends_ar: str | None
    lines: list[OfferLine]
    stats: dict[str, int]              # sent, waiting_channel, failed, removed, no_consent, queued, clicked
    requested_by: str
    created_ar: str
    decided_by: str | None
    decided_ar: str | None
    decision_note: str | None
    self_approved: bool
    stopped_by: str | None
    stopped_ar: str | None
    can_decide: bool
    can_cancel: bool
    can_stop: bool


class UnitOffer(BaseModel):
    """A unit's live offer, for the price desk ("الوحدة عليها عرض")."""
    code: str
    discount_ar: str                   # "خصم 5%" · "سعر العرض 9,100,000"
    ends_ar: str | None


class OfferDesk:
    def __init__(self, db: Database, clock: Clock, pricing: PricingService, mail: MailTransport, store: MediaStore,
                 site_url: str) -> None:
        self._db = db
        self._clock = clock
        self._pricing = pricing
        self._mail = mail
        self._store = store
        self._site = site_url.rstrip("/")

    # -------------------------------------------------------------------------------------------- preparing
    async def preview(self, me: Principal, draft: OfferDraft) -> OfferReview:
        async with self._db.session() as s:
            return await self._review(s, me, draft)

    async def submit(self, me: Principal, draft: OfferDraft) -> OfferOut:
        """A staff member's waits for an admin; an admin's is sent now — after the final review (`confirmed`)."""
        admin = me.role is StaffRole.ADMIN
        if admin and not draft.confirmed:
            raise Conflict("راجع العرض وأكّده الأول.")
        now = self._clock.now_utc()
        async with self._db.session() as s:
            review = await self._review(s, me, draft)
            if review.problems:
                raise ValidationFailed(review.problems[0], problems=review.problems)
            code = public_code("OF", 4)
            while await s.scalar(select(Offer.id).where(Offer.code == code)):
                code = public_code("OF", 4)
            today = self._clock.today_local()
            offer = Offer(code=code, kind=draft.kind, title=draft.title.strip(), discount_pct=draft.discount_pct,
                          plan_code=draft.plan_code, starts_on=draft.starts_on or today, ends_on=draft.ends_on,
                          audience=draft.audience, status=OfferStatus.PENDING, requested_by_id=me.subject_id,
                          created_at=now, self_approved=False)
            ids = dict((await s.execute(select(Unit.code, Unit.id).where(Unit.code.in_(draft.unit_codes)))).all())
            offer.units = [OfferUnit(unit_id=ids[c]) for c in draft.unit_codes]
            s.add(offer)
            await s.flush()
            s.add_all([OfferRecipient(offer_id=offer.id, customer_id=r.id, channel=r.channel, token=_token(),
                                      status=OfferDelivery.REMOVED if r.removed else OfferDelivery.QUEUED)
                       for r in review.recipients])
            s.add(self._audit(me, now, "offer.create", offer, after={"units": len(offer.units),
                                                                      "recipients": review.counts["all"]}))
            await s.commit()
        if admin:
            await self._approve(me, code, self_approved=True)
        return await self.offer(me, code)

    # -------------------------------------------------------------------------------------------- deciding
    async def approve(self, me: Principal, code: str) -> OfferOut:
        await self._approve(me, code, self_approved=False)
        return await self.offer(me, code)

    async def reject(self, me: Principal, code: str, note: str) -> OfferOut:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            offer = await self._locked(s, code)
            _waiting(offer)
            offer.status, offer.decided_by_id, offer.decided_at = OfferStatus.REJECTED, me.subject_id, now
            offer.decision_note = note.strip()
            s.add(self._audit(me, now, "offer.reject", offer, after={"note": offer.decision_note}))
            await s.commit()
        return await self.offer(me, code)

    async def cancel(self, me: Principal, code: str) -> OfferOut:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            offer = await self._locked(s, code)
            if offer.requested_by_id != me.subject_id:
                raise Forbidden("اللي جهّز العرض بس هو اللي يلغيه.")
            _waiting(offer)
            offer.status, offer.decided_at = OfferStatus.CANCELLED, now
            s.add(self._audit(me, now, "offer.cancel", offer))
            await s.commit()
        return await self.offer(me, code)

    async def stop(self, me: Principal, code: str) -> OfferOut:
        """An admin ends a live offer early: prices are back at once; emails already sent stay sent."""
        now = self._clock.now_utc()
        async with self._db.session() as s:
            offer = await self._locked(s, code)
            if offer.status is not OfferStatus.LIVE:
                raise Conflict(f"العرض ده {STATUS_AR[offer.status]}.")
            offer.status, offer.stopped_by_id, offer.stopped_at = OfferStatus.STOPPED, me.subject_id, now
            s.add(self._audit(me, now, "offer.stop", offer))
            await s.commit()
        return await self.offer(me, code)

    async def send(self, code: str) -> None:
        """Deliver an approved offer to everyone still queued, by their channel (run after the response)."""
        async with self._db.session() as s:
            offer = await s.scalar(select(Offer).where(Offer.code == code).options(selectinload(Offer.units)))
            if offer is None or offer.status is not OfferStatus.LIVE:
                return
            rows = (await s.execute(select(OfferRecipient, Customer)
                                    .join(Customer, OfferRecipient.customer_id == Customer.id)
                                    .where(OfferRecipient.offer_id == offer.id,
                                           OfferRecipient.status == OfferDelivery.QUEUED))).all()
            lines = await self._email_units(s, offer)
            plan = await self._plan_name(s, offer.plan_code)
        for rec, customer in rows:
            status = await self._deliver(offer, rec, customer, lines, plan)
            async with self._db.session() as s:
                row = await s.get(OfferRecipient, (rec.offer_id, rec.customer_id))
                if row is not None and row.status is OfferDelivery.QUEUED:
                    row.status = status
                    row.sent_at = self._clock.now_utc() if status is OfferDelivery.SENT else None
                    await s.commit()

    # -------------------------------------------------------------------------------------------- customers
    async def click(self, token: str, unit_code: str | None) -> str:
        """A link in an offer email was opened: counted once, then the unit's page (or the units page)."""
        async with self._db.session() as s:
            rec = await s.scalar(select(OfferRecipient).where(OfferRecipient.token == token))
            if rec is not None and rec.clicked_at is None:
                rec.clicked_at = self._clock.now_utc()
                await s.commit()
        code = (unit_code or "").strip().upper()
        safe = code if code and all(ch.isalnum() or ch == "-" for ch in code) and len(code) <= 10 else ""
        return f"{self._site}/units/{safe}" if safe else f"{self._site}/units"

    async def unsubscribe_info(self, token: str) -> dict[str, Any]:
        async with self._db.session() as s:
            customer = await self._by_token(s, token)
            return {"first_name": customer.first_name,
                    "subscribed": customer.marketing_email or customer.marketing_whatsapp}

    async def unsubscribe(self, token: str) -> dict[str, Any]:
        """One click from an offer email: no more marketing messages on any channel (their account page shows it,
        and they can turn it back on there)."""
        now = self._clock.now_utc()
        async with self._db.session() as s:
            customer = await self._by_token(s, token)
            if customer.marketing_email or customer.marketing_whatsapp:
                customer.marketing_email = customer.marketing_whatsapp = False
                lead_id = await s.scalar(select(Lead.id).where(Lead.customer_id == customer.id).limit(1))
                if lead_id:
                    s.add(Activity(lead_id=lead_id, kind=ActivityKind.NOTE, actor_type=ActorType.CUSTOMER,
                                   occurred_at=now, payload={"event": "unsubscribed"}))
                await s.commit()
            return {"first_name": customer.first_name, "subscribed": False}

    # -------------------------------------------------------------------------------------------- reading
    async def offers(self, me: Principal, tab: OffersTab = "live", page: int = 1) -> OffersOut:
        stmt = select(Offer).options(selectinload(Offer.units))
        if tab == "live":
            stmt = stmt.where(Offer.status == OfferStatus.LIVE)
        elif tab == "pending":
            stmt = stmt.where(Offer.status == OfferStatus.PENDING)
        else:
            stmt = stmt.where(Offer.status.not_in([OfferStatus.LIVE, OfferStatus.PENDING]))
        async with self._db.session() as s:
            total = await s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            pages = max(1, math.ceil(total / PAGE_SIZE))
            page = min(max(1, page), pages)
            offers = (await s.scalars(stmt.order_by(Offer.created_at.desc())
                                      .limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE))).all()
            reach = await self._reach(s, [o.id for o in offers])
            pending = await s.scalar(select(func.count()).select_from(Offer)
                                     .where(Offer.status == OfferStatus.PENDING)) or 0
        today = self._clock.today_local()
        tz = self._clock.tz
        rows = []
        for o in offers:
            sent, planned = reach.get(o.id, (0, 0))
            rows.append(OfferRow(code=o.code, title=o.title, kind_ar=KIND_AR[o.kind], status=o.status,
                                 status_ar=_status_ar(o, today), summary_ar=_summary(o),
                                 reach_ar=f"اتبعت لـ {sent} عميل" if o.status is not OfferStatus.PENDING
                                 else f"هيتبعت لـ {planned} عميل",
                                 created_ar=when_label(o.created_at.astimezone(tz))))
        return OffersOut(rows=rows, total=total, page=page, pages=pages, pending=pending)

    async def offer(self, me: Principal, code: str) -> OfferOut:
        async with self._db.session() as s:
            o = await s.scalar(select(Offer).where(Offer.code == code.strip().upper())
                               .options(selectinload(Offer.units)))
            if o is None:
                raise NotFound("العرض ده مش موجود.")
            counts = dict((await s.execute(select(OfferRecipient.status, func.count())
                                           .where(OfferRecipient.offer_id == o.id)
                                           .group_by(OfferRecipient.status))).all())
            clicked = await s.scalar(select(func.count()).select_from(OfferRecipient)
                                     .where(OfferRecipient.offer_id == o.id,
                                            OfferRecipient.clicked_at.is_not(None))) or 0
            names = dict((await s.execute(select(Staff.id, Staff.full_name).where(
                Staff.id.in_([i for i in (o.requested_by_id, o.decided_by_id, o.stopped_by_id) if i]))
            )).all())
            units = list((await s.scalars(select(Unit).where(Unit.id.in_(
                [u.unit_id for u in o.units if u.removed_at is None])).options(selectinload(Unit.unit_type)))).all())
        lines = await self._lines(units, o, None)
        today = self._clock.today_local()
        tz = self._clock.tz
        admin = me.role is StaffRole.ADMIN
        return OfferOut(
            code=o.code, title=o.title, kind=o.kind, kind_ar=KIND_AR[o.kind], status=o.status,
            status_ar=_status_ar(o, today), summary_ar=_summary(o), audience_ar=AUDIENCE_AR[o.audience],
            starts_ar=day_ar(o.starts_on), ends_ar=day_ar(o.ends_on) if o.ends_on else None, lines=lines,
            stats={**{d.value: counts.get(d, 0) for d in OfferDelivery}, "clicked": clicked},
            requested_by=names.get(o.requested_by_id, "موظف محذوف") if o.requested_by_id else "موظف محذوف",
            created_ar=when_label(o.created_at.astimezone(tz)),
            decided_by=names.get(o.decided_by_id) if o.decided_by_id else None,
            decided_ar=when_label(o.decided_at.astimezone(tz)) if o.decided_at else None,
            decision_note=o.decision_note, self_approved=o.self_approved,
            stopped_by=names.get(o.stopped_by_id) if o.stopped_by_id else None,
            stopped_ar=when_label(o.stopped_at.astimezone(tz)) if o.stopped_at else None,
            can_decide=admin and o.status is OfferStatus.PENDING,
            can_cancel=o.status is OfferStatus.PENDING and o.requested_by_id == me.subject_id,
            can_stop=admin and o.status is OfferStatus.LIVE and (o.ends_on is None or o.ends_on >= today))

    async def plans(self) -> list[dict[str, str]]:
        async with self._db.session() as s:
            rows = (await s.execute(select(PaymentPlan.code, PaymentPlan.name_ar)
                                    .where(PaymentPlan.is_active.is_(True)).order_by(PaymentPlan.code))).all()
        return [{"value": c, "label": n} for c, n in rows]

    async def pending_count(self) -> int:
        async with self._db.session() as s:
            return await s.scalar(select(func.count()).select_from(Offer)
                                  .where(Offer.status == OfferStatus.PENDING)) or 0

    async def unit_offers(self, unit_ids: list[uuid.UUID]) -> dict[uuid.UUID, UnitOffer]:
        """Each unit's live offer today (the price desk shows it and asks what a price change does to it)."""
        if not unit_ids:
            return {}
        async with self._db.session() as s:
            found = await live_offers(s, unit_ids, self._clock.today_local())
        out = {}
        for uid, (offer, item) in found.items():
            if item.offer_price_egp is not None:
                text = f"سعر العرض {item.offer_price_egp:,}"
            else:
                pct = item.discount_pct if item.discount_pct is not None else offer.discount_pct
                text = f"خصم {_pct(pct)}%" if pct else KIND_AR[offer.kind]
            out[uid] = UnitOffer(code=offer.code, discount_ar=text,
                                 ends_ar=day_ar(offer.ends_on) if offer.ends_on else None)
        return out

    # -------------------------------------------------------------------------------------------- internals
    async def _review(self, s: AsyncSession, me: Principal, draft: OfferDraft) -> OfferReview:
        today = self._clock.today_local()
        starts = draft.starts_on or today
        problems: list[str] = []
        warnings: list[str] = []
        if starts < today:
            problems.append("ميعاد البداية عدّى.")
        if draft.ends_on is not None and draft.ends_on < starts:
            problems.append("ميعاد النهاية لازم يكون بعد البداية.")
        if draft.discount_pct is not None and draft.discount_pct > BIG_DISCOUNT_PCT:
            warnings.append(f"الخصم {_pct(draft.discount_pct)}%، أكتر من {BIG_DISCOUNT_PCT}%. اتأكد إن الرقم مظبوط.")
        plan = await self._plan_name(s, draft.plan_code)
        if draft.plan_code and plan is None:
            problems.append("نظام السداد ده مش موجود.")
        units = list((await s.scalars(select(Unit).where(Unit.code.in_(draft.unit_codes))
                                      .options(selectinload(Unit.unit_type)))).all())
        missing = sorted(set(draft.unit_codes) - {u.code for u in units})
        if missing:
            problems.append("الوحدات دي مش موجودة: " + "، ".join(missing))
        lines = await self._lines(units, None, draft, starts=starts, s=s)
        problems += [f"{ln.code}: {ln.problem}" for ln in lines if ln.problem]

        audience_sizes = {a.value: len(await self._audience(s, a, units)) for a in OfferAudience}
        people = await self._audience(s, draft.audience, units)
        recent = await self._recent(s, [c.id for c in people])
        removed = set(draft.removed)
        recipients = [Recipient(id=c.id, name=c.full_name, channel=c.notify_channel,
                                channel_ar=CHANNEL_AR[c.notify_channel],
                                goes_now=c.notify_channel is NotifyChannel.EMAIL,
                                recent_ar=recent.get(c.id), removed=c.id in removed)
                      for c in sorted(people, key=lambda c: c.full_name)]
        kept = [r for r in recipients if not r.removed]
        if not kept:
            problems.append("مفيش عملاء هيوصلهم العرض.")
        counts = {"all": len(kept), "email": sum(r.goes_now for r in kept),
                  "waiting": sum(not r.goes_now for r in kept), "recent": sum(r.recent_ar is not None for r in kept),
                  "removed": len(recipients) - len(kept)}
        first = kept[0].name.split()[0] if kept else "أحمد"
        email = offer_email(draft.kind.value, first, self._preview_units(lines), plan_ar=plan,
                            pct=_pct(draft.discount_pct) if draft.discount_pct else None,
                            ends_ar=day_ar(draft.ends_on) if draft.ends_on else None,
                            cta=f"{self._site}/units", unsubscribe=f"{self._site}/unsubscribe/preview")
        return OfferReview(
            kind=draft.kind, kind_ar=KIND_AR[draft.kind], title=draft.title.strip(), audience=draft.audience,
            audience_ar=AUDIENCE_AR[draft.audience], lines=lines,
            starts_ar="النهارده" if starts == today else day_ar(starts),
            ends_ar=day_ar(draft.ends_on) if draft.ends_on else None,
            discount_ar=f"{_pct(draft.discount_pct)}%" if draft.discount_pct else None, plan_ar=plan,
            recipients=recipients, counts=counts, audience_sizes=audience_sizes, email_subject=email.subject,
            email_html=email.html, goes_live_now=me.role is StaffRole.ADMIN, problems=problems, warnings=warnings)

    async def _lines(self, units: list[Unit], offer: Offer | None, draft: OfferDraft | None, *,
                     starts: date | None = None, s: AsyncSession | None = None) -> list[OfferLine]:
        """Each unit's price without the offer, with it, and (for a draft) what blocks it."""
        quotes = await self._pricing.quotes_for(units) if units else {}
        busy: dict[uuid.UUID, str] = {}
        if draft is not None and s is not None and units:
            rows = (await s.execute(select(OfferUnit.unit_id, Offer.code).join(Offer, OfferUnit.offer_id == Offer.id)
                                    .where(OfferUnit.unit_id.in_([u.id for u in units]),
                                           OfferUnit.removed_at.is_(None),
                                           or_(Offer.status == OfferStatus.PENDING,
                                               (Offer.status == OfferStatus.LIVE)
                                               & or_(Offer.ends_on.is_(None), Offer.ends_on >= (starts or date.min))))
                                    )).all()
            busy = dict(rows)
        pct = draft.discount_pct if draft else (offer.discount_pct if offer else None)
        out = []
        for u in sorted(units, key=lambda x: x.code):
            q = quotes.get(u.code)
            # the list price: under a live offer the quote already holds the offer price
            base = (q.offer.list_price_egp if q and q.offer else q.price_egp) if q and q.status is QuoteStatus.OK \
                else None
            new = offer_price(base, pct, None, None)[0] if base and pct else None
            problem = None
            if draft is not None:
                if u.status is not UnitStatus.AVAILABLE or u.listed_at is None:
                    problem = "الوحدة مش متاحة على الموقع"
                elif u.id in busy:
                    problem = f"عليها عرض تاني {busy[u.id]}"
                elif draft.kind is OfferKind.DISCOUNT and base is None:
                    problem = "مالهاش سعر النهارده"
            out.append(OfferLine(code=u.code, type_ar=u.unit_type.name_ar, price=base, offer_price=new,
                                 price_ar=f"{base:,}" if base else "بيتحدّث",
                                 offer_price_ar=f"{new:,}" if new else None, problem=problem))
        return out

    def _preview_units(self, lines: list[OfferLine]) -> list[OfferUnitLine]:
        return [OfferUnitLine(code=ln.code, type_ar=ln.type_ar, price_egp=ln.offer_price or ln.price,
                              was_egp=ln.price if ln.offer_price else None, cover_url=None,
                              link=f"{self._site}/units/{ln.code}") for ln in lines]

    async def _email_units(self, s: AsyncSession, offer: Offer) -> list[tuple[OfferLine, str | None]]:
        ids = [u.unit_id for u in offer.units if u.removed_at is None]
        units = list((await s.scalars(select(Unit).where(Unit.id.in_(ids))
                                      .options(selectinload(Unit.unit_type)))).all())
        lines = await self._lines(units, offer, None)
        covers = dict((await s.execute(select(Unit.code, UnitMedia.uri).join(UnitMedia, UnitMedia.unit_id == Unit.id)
                                       .where(Unit.id.in_(ids), UnitMedia.kind == MediaKind.PHOTO,
                                              UnitMedia.sort_order == 0))).all())
        return [(ln, f"{self._site}{self._store.url(covers[ln.code] + '/' + CARD)}" if ln.code in covers else None)
                for ln in lines]

    async def _deliver(self, offer: Offer, rec: OfferRecipient, customer: Customer,
                       lines: list[tuple[OfferLine, str | None]], plan: str | None) -> OfferDelivery:
        """Consent and contact checked again now; email goes out, other channels wait for theirs."""
        if customer.deleted_at is not None or not (customer.marketing_email or customer.marketing_whatsapp):
            return OfferDelivery.NO_CONSENT
        if customer.notify_channel is not NotifyChannel.EMAIL:
            return OfferDelivery.WAITING_CHANNEL
        if not customer.marketing_email or not customer.email or customer.email_verified_at is None:
            return OfferDelivery.NO_CONSENT
        click = f"{self._site}/api/v1/offers/c/{rec.token}"
        units = [OfferUnitLine(code=ln.code, type_ar=ln.type_ar, price_egp=ln.offer_price or ln.price,
                               was_egp=ln.price if ln.offer_price else None, cover_url=cover,
                               link=f"{click}?u={ln.code}") for ln, cover in lines]
        email = offer_email(offer.kind.value, customer.first_name, units, plan_ar=plan,
                            pct=_pct(offer.discount_pct) if offer.discount_pct else None,
                            ends_ar=day_ar(offer.ends_on) if offer.ends_on else None, cta=click,
                            unsubscribe=f"{self._site}/unsubscribe/{rec.token}")
        try:
            await self._mail.deliver(Contact(ContactKind.EMAIL, customer.email), email, "offer")
        except Exception:
            log.exception("offer_email_failed", offer=offer.code)
            return OfferDelivery.FAILED
        return OfferDelivery.SENT

    async def _approve(self, me: Principal, code: str, *, self_approved: bool) -> None:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            offer = await self._locked(s, code)
            _waiting(offer)
            if not self_approved and me.role is not StaffRole.ADMIN:
                raise Forbidden("الموافقة للأدمن بس.")
            today = self._clock.today_local()
            if offer.ends_on is not None and offer.ends_on < today:
                raise Conflict("ميعاد نهاية العرض عدّى. جهّزه تاني.")
            offer.starts_on = max(offer.starts_on, today)
            offer.status, offer.decided_by_id, offer.decided_at = OfferStatus.LIVE, me.subject_id, now
            offer.self_approved = self_approved
            s.add(self._audit(me, now, "offer.approve", offer, after={"self": self_approved}))
            await s.commit()

    async def _audience(self, s: AsyncSession, audience: OfferAudience, units: list[Unit]) -> list[Customer]:
        """Real customers who agreed to marketing messages and can be reached on their channel, narrowed by the
        audience choice."""
        stmt = select(Customer).where(Customer.is_guest.is_(False), Customer.is_synthetic.is_(False),
                                      Customer.deleted_at.is_(None),
                                      or_((Customer.notify_channel == NotifyChannel.EMAIL)
                                          & Customer.marketing_email.is_(True)
                                          & Customer.email_verified_at.is_not(None),
                                          (Customer.notify_channel != NotifyChannel.EMAIL)
                                          & Customer.marketing_whatsapp.is_(True)))
        ids = [u.id for u in units]
        if audience is OfferAudience.FAVORITES:
            stmt = stmt.where(Customer.id.in_(select(Favorite.customer_id).where(Favorite.unit_id.in_(ids))))
        elif audience is OfferAudience.MATCHING:
            types = {u.unit_type_code.value for u in units}
            quotes = await self._pricing.quotes_for(units) if units else {}
            prices = [q.price_egp for q in quotes.values() if q.price_egp]
            cheapest = min(prices) if prices else None
            wants_type = select(Lead.customer_id).join(LeadPreference, LeadPreference.lead_id == Lead.id).where(
                LeadPreference.field == PreferenceField.UNIT_TYPE, LeadPreference.status.in_(_KNOWN),
                LeadPreference.value.in_(types))
            stmt = stmt.where(Customer.id.in_(wants_type))
            if cheapest is not None:
                budgets = (await s.execute(select(Lead.customer_id, LeadPreference.value)
                                           .join(LeadPreference, LeadPreference.lead_id == Lead.id)
                                           .where(LeadPreference.field == PreferenceField.BUDGET_TOTAL,
                                                  LeadPreference.status.in_(_KNOWN)))).all()
                too_low = {cid for cid, v in budgets if v and v.isdigit() and int(v) < cheapest}
                if too_low:
                    stmt = stmt.where(Customer.id.not_in(too_low))
        return list((await s.scalars(stmt)).all())

    async def _recent(self, s: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
        """Who was sent an offer in the last 3 days: "اتبعتله عرض النهارده / امبارح / من يومين"."""
        if not ids:
            return {}
        since = self._clock.now_utc() - timedelta(days=RECENT_DAYS)
        rows = (await s.execute(select(OfferRecipient.customer_id, func.max(OfferRecipient.sent_at))
                                .where(OfferRecipient.customer_id.in_(ids), OfferRecipient.sent_at >= since)
                                .group_by(OfferRecipient.customer_id))).all()
        today = self._clock.today_local()
        out = {}
        for cid, at in rows:
            if at is None:
                continue
            days = (today - at.astimezone(self._clock.tz).date()).days
            out[cid] = ("اتبعتله عرض النهارده" if days <= 0 else "اتبعتله عرض امبارح" if days == 1
                        else "اتبعتله عرض من يومين" if days == 2 else f"اتبعتله عرض من {days} أيام")
        return out

    @staticmethod
    async def _reach(s: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int]]:
        if not ids:
            return {}
        rows = (await s.execute(select(OfferRecipient.offer_id, OfferRecipient.status, func.count())
                                .where(OfferRecipient.offer_id.in_(ids))
                                .group_by(OfferRecipient.offer_id, OfferRecipient.status))).all()
        out: dict[uuid.UUID, list[int]] = {}
        for oid, status, n in rows:
            sent_planned = out.setdefault(oid, [0, 0])
            if status is OfferDelivery.SENT:
                sent_planned[0] += n
            if status is not OfferDelivery.REMOVED:
                sent_planned[1] += n
        return {k: (v[0], v[1]) for k, v in out.items()}

    @staticmethod
    async def _plan_name(s: AsyncSession, code: str | None) -> str | None:
        if not code:
            return None
        return await s.scalar(select(PaymentPlan.name_ar).where(PaymentPlan.code == code))

    @staticmethod
    async def _by_token(s: AsyncSession, token: str) -> Customer:
        customer = await s.scalar(select(Customer).join(OfferRecipient, OfferRecipient.customer_id == Customer.id)
                                  .where(OfferRecipient.token == token))
        if customer is None or customer.deleted_at is not None:
            raise NotFound("الرابط ده مش شغال.")
        return customer

    @staticmethod
    async def _locked(s: AsyncSession, code: str) -> Offer:
        offer = await s.scalar(select(Offer).where(Offer.code == code.strip().upper()).with_for_update())
        if offer is None:
            raise NotFound("العرض ده مش موجود.")
        return offer

    def _audit(self, me: Principal, now: datetime, action: str, offer: Offer, *,
               after: dict[str, Any] | None = None) -> AuditLog:
        return AuditLog(occurred_at=now, actor_type=ActorType.STAFF, actor_id=str(me.subject_id), action=action,
                        entity_type="offer", entity_id=str(offer.id), after={"code": offer.code, **(after or {})})


# ------------------------------------------------------------------------------------------------------- helpers
def _token() -> str:
    return secrets.token_hex(16)


def _pct(value: Decimal | None) -> str:
    return f"{(value or Decimal(0)).normalize():f}"


def _waiting(offer: Offer) -> None:
    if offer.status is not OfferStatus.PENDING:
        raise Conflict(f"العرض ده {STATUS_AR[offer.status]}.")


def _status_ar(o: Offer, today: date) -> str:
    if o.status is OfferStatus.LIVE and o.ends_on is not None and o.ends_on < today:
        return "خلص"
    if o.status is OfferStatus.LIVE and o.starts_on > today:
        return f"يبدأ {day_ar(o.starts_on)}"
    return STATUS_AR[o.status]


def _summary(o: Offer) -> str:
    n = len([u for u in o.units if u.removed_at is None])
    count = "وحدة" if n == 1 else ("وحدتين" if n == 2 else f"{n} وحدات")
    head = f"خصم {_pct(o.discount_pct)}%" if o.discount_pct else KIND_AR[o.kind]
    tail = f" · لحد {day_ar(o.ends_on)}" if o.ends_on else ""
    return f"{head} · {count}{tail}"
