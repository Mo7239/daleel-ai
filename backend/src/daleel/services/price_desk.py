"""The team dashboard's "الأسعار" (batch S5): today's prices, preparing a change, and approving it.

    the board       every available unit: its price today, the price per m², until when it holds, and what is going
                    on (a request waiting, its validity ending within 30 days, two sources disagreeing, or no price
                    yet — a unit just added stays hidden until its first price goes live)
    preparing       three ways, one review: by a percentage (+5% / -3%, to the nearest 1,000 EGP), a price typed for
                    each unit, or "جدّد" (the same price, a new validity). Each change has a start day (today or later)
                    and a validity: open-ended or until a day. The reason stays inside the team
    who decides     a staff member's change waits for any admin (approve / reject with a note); an admin's own goes
                    live as soon as they confirm the final review (the screen shows everything first)
    going live      a new price list version ("v3") holding the units changed; each unit's previous price ends the
                    day before the new one starts. Nothing is overwritten or deleted, so every price a unit ever had
                    stays (its page shows them)

Until a change goes live the site and Daleel keep the price they had. A unit may be in one waiting request at a
time, and a unit with a price scheduled for a later day takes no other change until that day — so two changes can
never both claim the same day. If a price a request started from changed anyway (its validity ended, the unit was
sold), approving it is refused and the request is marked "stale": prepare it again.
"""
from __future__ import annotations

import math
import re
import uuid
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.auth.sessions import Principal
from daleel.core.clock import Clock
from daleel.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from daleel.core.ids import public_code
from daleel.db.models import (
    AuditLog,
    Booking,
    Building,
    Customer,
    Favorite,
    Phase,
    PriceList,
    PriceRequest,
    PriceRequestLine,
    Project,
    Staff,
    Unit,
    UnitPrice,
    ViewingSlot,
)
from daleel.db.session import Database
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import (
    ActorType,
    ApprovalStatus,
    BookingStatus,
    Market,
    OfferAction,
    PriceListKind,
    PriceMethod,
    PriceRequestStatus,
    StaffRole,
    UnitStatus,
)
from daleel.domain.pricing import PriceQuote, QuoteStatus
from daleel.repositories.pricing import ListedPrice, PricingRepository
from daleel.services.leads import ProjectDirectory
from daleel.services.pricing import PricingService, live_offers

if TYPE_CHECKING:
    from daleel.services.offer_desk import OfferDesk

PAGE_SIZE = 25
EXPIRING_DAYS = 30
BIG_CHANGE_PCT = 20
# a percentage change is rounded to this: a flat for sale's total to 1,000, a flat for rent's monthly rent to 50
ROUND_TO: dict[Market, int] = {Market.SALE: 1000, Market.RENT: 50, Market.LAND: 1000}
# a flat for sale's total price / a flat for rent's monthly rent (batch R1)
PRICE_RANGE: dict[Market, tuple[int, int]] = {Market.SALE: (100_000, 10_000_000_000), Market.RENT: (500, 5_000_000),
                                              Market.LAND: (100_000, 10_000_000_000)}
MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر",
          "ديسمبر"]
STATUS_AR = {PriceRequestStatus.PENDING: "مستني موافقة", PriceRequestStatus.APPROVED: "اتوافق عليه",
             PriceRequestStatus.REJECTED: "اترفض", PriceRequestStatus.CANCELLED: "اتلغى",
             PriceRequestStatus.STALE: "محتاج يتجهز تاني"}
METHOD_AR = {PriceMethod.PERCENT: "بنسبة", PriceMethod.FIXED: "سعر لكل وحدة", PriceMethod.RENEW: "تجديد",
             PriceMethod.NEW_UNIT: "سعر وحدة جديدة"}
_LIVE = (ApprovalStatus.ACTIVE, ApprovalStatus.EXPIRED)

BoardView = Literal["all", "expiring", "pending", "unpriced", "conflict"]
RequestsTab = Literal["pending", "mine", "done"]


def day_ar(d: date) -> str:
    """date(2026, 12, 31) → "31 ديسمبر 2026"."""
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


# ------------------------------------------------------------------------------------------------------- input
class PriceDraft(BaseModel):
    """Input: a price change. `percent` for PERCENT, `prices` (code → EGP) for FIXED, nothing more for RENEW.
    `starts_on` None = today; `valid_until` None = open-ended. `confirmed`: an admin's final review was shown."""
    method: Literal[PriceMethod.PERCENT, PriceMethod.FIXED, PriceMethod.RENEW]
    unit_codes: list[str] = Field(default_factory=list, max_length=300)
    percent: Decimal | None = Field(default=None, ge=-50, le=100, decimal_places=2)
    prices: dict[str, int] | None = Field(default=None, max_length=300)
    starts_on: date | None = None
    valid_until: date | None = None
    reason: str = Field(min_length=3, max_length=300)
    offers: dict[str, OfferChoice] = Field(default_factory=dict, max_length=300)   # code → its live offer's fate
    confirmed: bool = False

    @model_validator(mode="after")
    def _shape(self) -> PriceDraft:
        if self.method is PriceMethod.PERCENT and (self.percent is None or self.percent == 0):
            raise ValueError("اكتب النسبة (مثلًا 5 أو -3).")
        if self.method is PriceMethod.FIXED:
            if not self.prices:
                raise ValueError("اكتب سعر كل وحدة.")
            self.unit_codes = list(self.prices)
        if not self.unit_codes:
            raise ValueError("اختار وحدة واحدة على الأقل.")
        self.unit_codes = list(dict.fromkeys(c.strip().upper() for c in self.unit_codes))
        if self.prices:
            self.prices = {c.strip().upper(): p for c, p in self.prices.items()}
        self.offers = {c.strip().upper(): o for c, o in self.offers.items()}
        return self


class OfferChoice(BaseModel):
    """Input: what a price change does to the unit's live offer: keep its terms on the new price, take the unit out
    of it, or give it a new discount (a percentage, or a set offer price)."""
    action: OfferAction
    pct: Decimal | None = Field(default=None, gt=0, lt=100, decimal_places=2)
    price: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _shape(self) -> OfferChoice:
        if self.action is OfferAction.REPLACE and (self.pct is None) == (self.price is None):
            raise ValueError("اكتب نسبة الخصم الجديدة أو سعر العرض.")
        if self.action is not OfferAction.REPLACE:
            self.pct = self.price = None
        return self


class DecisionIn(BaseModel):
    """Input: rejecting needs a note (the team sees it)."""
    note: str = Field(min_length=3, max_length=300)


# ------------------------------------------------------------------------------------------------------- output
class PendingMark(BaseModel):
    code: str
    new_price_ar: str


class BoardRow(BaseModel):
    code: str
    type_ar: str
    building: str
    area_m2: float
    price: int | None
    price_ar: str                      # "9,125,000" · "بيتحدّث" · "لسه مالهاش سعر"
    per_m2_ar: str | None
    until_ar: str | None               # "31 ديسمبر 2026" · None (open-ended or no price)
    open_ended: bool
    expiring: bool                     # its price ends within 30 days
    conflict: bool                     # two sources disagree (an unconfirmed addendum): "بيتحدّث"
    listed: bool                       # False: just added, hidden until its first price goes live
    pending: PendingMark | None


class BoardOut(BaseModel):
    project: str                       # whose units (batch R1)
    project_ar: str
    market: Market                     # rent: every price on the board is a monthly rent
    rows: list[BoardRow]
    total: int
    page: int
    pages: int
    counts: dict[str, int]             # all, expiring, pending, unpriced, conflict


class UnitOfferOut(BaseModel):
    code: str                          # "OF-4QT2"
    discount_ar: str                   # "خصم 5%"
    ends_ar: str | None


class DraftLine(BaseModel):
    code: str
    type_ar: str
    old: int | None
    old_ar: str
    new: int | None
    new_ar: str
    diff_pct: float | None             # +5.0 / -3.0
    favorites: int
    upcoming: int                      # viewings still to come
    warnings: list[str]                # "التغيير 25%" · "عليها معاينة جاية"
    problem: str | None                # blocks the whole change ("عليها طلب مستني PR-7K2Q")
    offer: UnitOfferOut | None = None  # the unit's live offer ("العروض"): the change must say what happens to it
    offer_choice_ar: str | None = None  # what it will do: "العرض يفضل بنفس الشروط" …


class DraftOut(BaseModel):
    """Output: the review of a change before it is sent (or, for an admin, published)."""
    method: PriceMethod
    method_ar: str
    lines: list[DraftLine]
    starts_on: date
    starts_ar: str
    valid_until: date | None
    validity_ar: str                   # "مفتوحة" · "لحد 31 يناير 2027"
    reason: str
    goes_live_now: bool                # an admin publishes at once; a staff member's waits for an admin
    problems: list[str]                # anything here blocks it
    warnings: list[str]


class RequestRow(BaseModel):
    code: str
    summary_ar: str                    # "3 وحدات · +5%" · "A-019 · سعر جديد" · "وحدة جديدة A-616"
    status: PriceRequestStatus
    status_ar: str
    requested_by: str
    created_ar: str


class RequestsOut(BaseModel):
    rows: list[RequestRow]
    total: int
    page: int
    pages: int
    pending: int


class RequestOut(BaseModel):
    code: str
    method: PriceMethod
    method_ar: str
    summary_ar: str
    status: PriceRequestStatus
    status_ar: str
    reason: str
    starts_ar: str
    validity_ar: str
    requested_by: str
    created_ar: str
    decided_by: str | None
    decided_ar: str | None
    decision_note: str | None
    self_approved: bool
    version: str | None                # the price list it became ("v3")
    lines: list[DraftLine]
    can_decide: bool                   # an admin, and it is waiting
    can_cancel: bool                   # whoever prepared it, while it is waiting


class CountsOut(BaseModel):
    pending: int                       # waiting for an admin (the menu badge, for admins)
    expiring: int


class PriceLine(BaseModel):
    """One price a unit had (its unit page in "الوحدات")."""
    price_ar: str
    version: str
    from_ar: str
    until_ar: str                      # "مفتوحة" when open-ended
    current: bool
    approved_by: str | None


_WITH_PROJECT = (selectinload(Unit.unit_type),
                 selectinload(Unit.building).selectinload(Building.phase).selectinload(Phase.project))


class _Unit:
    """A unit with what the desk needs to judge a change to it."""
    __slots__ = ("favorites", "listed", "quote", "unit", "upcoming")

    def __init__(self, unit: Unit, listed: list[ListedPrice], quote: PriceQuote, favorites: int, upcoming: int):
        self.unit, self.listed, self.quote, self.favorites, self.upcoming = unit, listed, quote, favorites, upcoming


class PriceDesk:
    def __init__(self, db: Database, clock: Clock, projects: ProjectDirectory, offers: OfferDesk) -> None:
        self._db = db
        self._clock = clock
        self._projects = projects
        self._offers = offers

    # -------------------------------------------------------------------------------------------- the board
    async def board(self, q: str = "", building: uuid.UUID | None = None, view: BoardView = "all",
                    page: int = 1, project: str | None = None) -> BoardOut:
        """`project`: one project's units (its code); none → the main project (batch R1: a board is one project,
        so its prices are all of one kind — totals or monthly rents)."""
        project_id = await self._projects.project_id(project)
        rows = await self._rows(q, building, project_id)
        async with self._db.session() as s:
            p = await s.get(Project, project_id)
            assert p is not None                           # project_id() only returns existing projects
        counts = {"all": len(rows), "expiring": sum(r.expiring for r in rows),
                  "pending": sum(r.pending is not None for r in rows), "unpriced": sum(not r.listed for r in rows),
                  "conflict": sum(r.conflict for r in rows)}
        shown = rows if view == "all" else [r for r in rows if _matches(r, view)]
        pages = max(1, math.ceil(len(shown) / PAGE_SIZE))
        page = min(max(1, page), pages)
        return BoardOut(project=p.code, project_ar=p.name_ar, market=p.market,
                        rows=shown[(page - 1) * PAGE_SIZE:page * PAGE_SIZE], total=len(shown), page=page,
                        pages=pages, counts=counts)

    async def counts(self) -> CountsOut:
        """The menu badge: requests waiting and prices ending soon — every project's."""
        rows = await self._rows("", None, None)
        return CountsOut(pending=await self._pending_count(), expiring=sum(r.expiring for r in rows))

    async def _rows(self, q: str, building: uuid.UUID | None, project_id: uuid.UUID | None) -> list[BoardRow]:
        """The available units' rows (one project's, or every project's for `None`), by code."""
        stmt = (select(Unit).join(Building, Unit.building_id == Building.id).join(Phase, Building.phase_id == Phase.id)
                .where(Unit.status == UnitStatus.AVAILABLE).options(*_WITH_PROJECT).order_by(Unit.code))
        if project_id is not None:
            stmt = stmt.where(Phase.project_id == project_id)
        if q.strip():
            stmt = stmt.where(Unit.code.like(f"%{q.strip().upper().replace('%', '')}%"))
        if building:
            stmt = stmt.where(Unit.building_id == building)
        async with self._db.session() as s:
            units = list((await s.scalars(stmt)).all())
            known = await self._known(s, units)
            pending = await self._pending_marks(s, [u.id for u in units])
        today = self._clock.today_local()
        return [self._row(known[u.id], pending.get(u.id), today) for u in units]

    async def unit_prices(self, unit_id: uuid.UUID) -> list[PriceLine]:
        """Every price the unit had in an approved list, newest first (the unit page's "أسعارها")."""
        async with self._db.session() as s:
            listed = await PricingRepository(s).prices_for_unit(unit_id)
            approvers = dict((await s.execute(select(Staff.id, Staff.full_name))).all())
        today = self._clock.today_local()
        out = []
        for lp in reversed(listed):
            if lp.price_list.status not in _LIVE or (lp.ends is not None and lp.ends < lp.starts):
                continue                                           # never approved, or replaced before it started
            out.append(PriceLine(price_ar=f"{lp.price_egp:,}", version=lp.price_list.version,
                                 from_ar=day_ar(lp.starts), until_ar=day_ar(lp.ends) if lp.ends else "مفتوحة",
                                 current=lp.in_force(today) and lp.price_list.status is ApprovalStatus.ACTIVE,
                                 approved_by=approvers.get(lp.price_list.approved_by_id)
                                 if lp.price_list.approved_by_id else None))
        return out

    # -------------------------------------------------------------------------------------------- preparing
    async def preview(self, me: Principal, draft: PriceDraft) -> DraftOut:
        async with self._db.session() as s:
            return await self._review(s, me, draft)

    async def submit(self, me: Principal, draft: PriceDraft) -> RequestOut:
        """A staff member's change waits for an admin; an admin's goes live now — but only after the final review
        (`confirmed`)."""
        admin = me.role is StaffRole.ADMIN
        if admin and not draft.confirmed:
            raise Conflict("راجع التعديل وأكّده الأول.")
        now = self._clock.now_utc()
        async with self._db.session() as s:
            review = await self._review(s, me, draft)
            if review.problems:
                raise ValidationFailed(review.problems[0], problems=review.problems)
            request = await self._new_request(s, me, draft.method, draft.percent, draft.reason, review.starts_on,
                                              draft.valid_until, now,
                                              [(line.code, line.old, line.new) for line in review.lines],
                                              {c: o for c, o in draft.offers.items()
                                               if any(ln.code == c and ln.offer for ln in review.lines)})
            await s.commit()
            code = request.code
        if admin:
            await self._approve(me, code, self_approved=True)
        return await self.request(me, code)

    async def submit_new_unit(self, me: Principal, unit_id: uuid.UUID, price: int, valid_until: date | None,
                              *, confirmed: bool) -> str:
        """The first price of a unit just added from "وحدة جديدة" (it stays hidden until this goes live). Returns the
        request code. The caller made the unit in the same flow."""
        admin = me.role is StaffRole.ADMIN
        if admin and not confirmed:
            raise Conflict("راجع الوحدة وسعرها وأكّد الأول.")
        today = self._clock.today_local()
        if valid_until is not None and valid_until < today:
            raise ValidationFailed("ميعاد نهاية السعر عدّى.")
        async with self._db.session() as s:
            unit = await s.scalar(select(Unit).where(Unit.id == unit_id).options(*_WITH_PROJECT))
            if unit is None:
                raise NotFound("الوحدة دي مش موجودة.")
            check_price(price, _market(unit))
            request = await self._new_request(s, me, PriceMethod.NEW_UNIT, None, "سعر وحدة جديدة", today, valid_until,
                                              self._clock.now_utc(), [(unit.code, None, price)])
            await s.commit()
            code = request.code
        if admin:
            await self._approve(me, code, self_approved=True)
        return code

    # -------------------------------------------------------------------------------------------- deciding
    async def approve(self, me: Principal, code: str) -> RequestOut:
        await self._approve(me, code, self_approved=False)
        return await self.request(me, code)

    async def reject(self, me: Principal, code: str, note: str) -> RequestOut:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            req = await self._locked(s, code)
            self._waiting(req)
            req.status, req.decided_by_id, req.decided_at = PriceRequestStatus.REJECTED, me.subject_id, now
            req.decision_note = note.strip()
            s.add(self._audit(me, now, "price_request.reject", req, after={"note": req.decision_note}))
            await s.commit()
        return await self.request(me, code)

    async def cancel(self, me: Principal, code: str) -> RequestOut:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            req = await self._locked(s, code)
            if req.requested_by_id != me.subject_id:
                raise Forbidden("اللي جهّز الطلب بس هو اللي يلغيه.")
            self._waiting(req)
            req.status, req.decided_at = PriceRequestStatus.CANCELLED, now
            s.add(self._audit(me, now, "price_request.cancel", req))
            await s.commit()
        return await self.request(me, code)

    # -------------------------------------------------------------------------------------------- requests
    async def requests(self, me: Principal, tab: RequestsTab = "pending", page: int = 1) -> RequestsOut:
        stmt = select(PriceRequest).options(selectinload(PriceRequest.lines))
        if tab == "pending":
            stmt = stmt.where(PriceRequest.status == PriceRequestStatus.PENDING)
        elif tab == "mine":
            stmt = stmt.where(PriceRequest.requested_by_id == me.subject_id)
        else:
            stmt = stmt.where(PriceRequest.status != PriceRequestStatus.PENDING)
        async with self._db.session() as s:
            total = await s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            pages = max(1, math.ceil(total / PAGE_SIZE))
            page = min(max(1, page), pages)
            reqs = (await s.scalars(stmt.order_by(PriceRequest.created_at.desc())
                                    .limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE))).all()
            names = await self._names(s, [r.requested_by_id for r in reqs])
            codes = await self._codes(s, [line.unit_id for r in reqs for line in r.lines])
        tz = self._clock.tz
        rows = [RequestRow(code=r.code, summary_ar=_summary(r, codes), status=r.status, status_ar=STATUS_AR[r.status],
                           requested_by=names.get(r.requested_by_id, "موظف محذوف"),
                           created_ar=when_label(r.created_at.astimezone(tz))) for r in reqs]
        return RequestsOut(rows=rows, total=total, page=page, pages=pages, pending=await self._pending_count())

    async def request(self, me: Principal, code: str) -> RequestOut:
        async with self._db.session() as s:
            req = await s.scalar(select(PriceRequest).where(PriceRequest.code == code.strip().upper())
                                 .options(selectinload(PriceRequest.lines)))
            if req is None:
                raise NotFound("الطلب ده مش موجود.")
            units = list((await s.scalars(select(Unit).where(Unit.id.in_([ln.unit_id for ln in req.lines]))
                                          .options(selectinload(Unit.unit_type), selectinload(Unit.building)))).all())
            known = await self._known(s, units)
            names = await self._names(s, [req.requested_by_id, req.decided_by_id])
            version = await s.scalar(select(PriceList.version).where(PriceList.id == req.price_list_id)) \
                if req.price_list_id else None
        by_id = {u.id: u for u in units}
        lines = []
        for ln in sorted(req.lines, key=lambda x: by_id[x.unit_id].code if x.unit_id in by_id else ""):
            k = known.get(ln.unit_id)
            if k is None:
                continue
            line = _line(k, ln.old_price_egp, ln.new_price_egp, None)
            if ln.offer_action is not None:
                line.offer_choice_ar = _choice_ar(ln.offer_action, ln.offer_pct, ln.offer_price_egp)
            lines.append(line)
        tz = self._clock.tz
        waiting = req.status is PriceRequestStatus.PENDING
        return RequestOut(
            code=req.code, method=req.method, method_ar=METHOD_AR[req.method],
            summary_ar=_summary(req, {u.id: u.code for u in units}), status=req.status,
            status_ar=STATUS_AR[req.status], reason=req.reason, starts_ar=day_ar(req.starts_on),
            validity_ar=_validity_ar(req.valid_until), requested_by=names.get(req.requested_by_id, "موظف محذوف"),
            created_ar=when_label(req.created_at.astimezone(tz)),
            decided_by=names.get(req.decided_by_id) if req.decided_by_id else None,
            decided_ar=when_label(req.decided_at.astimezone(tz)) if req.decided_at else None,
            decision_note=req.decision_note, self_approved=req.self_approved, version=version, lines=lines,
            can_decide=waiting and me.role is StaffRole.ADMIN,
            can_cancel=waiting and req.requested_by_id == me.subject_id)

    # -------------------------------------------------------------------------------------------- internals
    async def _review(self, s: AsyncSession, me: Principal, draft: PriceDraft) -> DraftOut:
        today = self._clock.today_local()
        starts = draft.starts_on or today
        problems: list[str] = []
        if starts < today:
            problems.append("ميعاد البداية عدّى. اختار النهارده أو يوم جاي.")
        if starts > today + timedelta(days=366):
            problems.append("ميعاد البداية بعيد أوي (أكتر من سنة).")
        if draft.valid_until is not None and draft.valid_until < starts:
            problems.append("ميعاد النهاية لازم يكون بعد ميعاد البداية.")
        units = list((await s.scalars(select(Unit).where(Unit.code.in_(draft.unit_codes))
                                      .options(*_WITH_PROJECT))).all())
        missing = sorted(set(draft.unit_codes) - {u.code for u in units})
        if missing:
            problems.append("الوحدات دي مش موجودة: " + "، ".join(missing))
        known = await self._known(s, units)
        pending = await self._pending_marks(s, [u.id for u in units])
        offers = await self._offers.unit_offers([u.id for u in units])
        lines = []
        for u in sorted(units, key=lambda x: x.code):
            k = known[u.id]
            old = k.quote.price_egp if k.quote.status is QuoteStatus.OK else None
            new, problem = self._proposed(draft, k, old, today, pending.get(u.id))
            line = _line(k, old, new, problem)
            live = offers.get(u.id)
            if live is not None and draft.method is not PriceMethod.RENEW:
                line.offer = UnitOfferOut(code=live.code, discount_ar=live.discount_ar, ends_ar=live.ends_ar)
                choice = draft.offers.get(u.code)
                if choice is None:
                    line.problem = line.problem or f"عليها عرض {live.code} ({live.discount_ar}): اختار هيحصل فيه إيه"
                elif choice.price is not None and new is not None and choice.price >= new:
                    line.problem = line.problem or "سعر العرض لازم يكون أقل من السعر الجديد"
                else:
                    line.offer_choice_ar = _choice_ar(choice.action, choice.pct, choice.price)
            lines.append(line)
        problems += [f"{ln.code}: {ln.problem}" for ln in lines if ln.problem]
        warnings = [f"{ln.code}: {w}" for ln in lines for w in ln.warnings]
        return DraftOut(method=draft.method, method_ar=METHOD_AR[draft.method], lines=lines, starts_on=starts,
                        starts_ar="النهارده" if starts == today else day_ar(starts), valid_until=draft.valid_until,
                        validity_ar=_validity_ar(draft.valid_until), reason=draft.reason.strip(),
                        goes_live_now=me.role is StaffRole.ADMIN, problems=problems, warnings=warnings)

    def _proposed(self, draft: PriceDraft, k: _Unit, old: int | None, today: date,
                  pending: PendingMark | None) -> tuple[int | None, str | None]:
        """The new price for one unit, or why it can't change."""
        if k.unit.status is not UnitStatus.AVAILABLE:
            return None, "الوحدة مش متاحة"
        if pending is not None:
            return None, f"عليها طلب مستني {pending.code}"
        scheduled = [lp for lp in k.listed if lp.price_list.status is ApprovalStatus.ACTIVE and lp.starts > today
                     and (lp.ends is None or lp.ends >= lp.starts)]
        if scheduled:
            return None, f"عليها سعر متجدول يبدأ {day_ar(scheduled[0].starts)}"
        if draft.method is PriceMethod.FIXED:
            price = (draft.prices or {}).get(k.unit.code)
            if price is None:
                return None, "اكتب سعرها"
            try:
                check_price(price, _market(k.unit))
            except ValidationFailed as e:
                return price, e.message_ar
            return price, None
        if old is None:
            return None, "مالهاش سعر النهارده: استخدم \"سعر لكل وحدة\""
        if draft.method is PriceMethod.RENEW:
            return old, None
        assert draft.percent is not None
        raw = Decimal(old) * (Decimal(100) + draft.percent) / Decimal(100)
        step = ROUND_TO[_market(k.unit)]
        price = int((raw / step).quantize(Decimal(1), rounding=ROUND_HALF_UP)) * step
        return price, None

    async def _new_request(self, s: AsyncSession, me: Principal, method: PriceMethod, percent: Decimal | None,
                           reason: str, starts: date, until: date | None, now: datetime,
                           lines: list[tuple[str, int | None, int | None]],
                           offers: dict[str, OfferChoice] | None = None) -> PriceRequest:
        code = public_code("PR", 4)
        while await s.scalar(select(PriceRequest.id).where(PriceRequest.code == code)):
            code = public_code("PR", 4)
        ids = dict((await s.execute(select(Unit.code, Unit.id).where(Unit.code.in_([c for c, _, _ in lines])))).all())
        request = PriceRequest(code=code, method=method, percent=percent, reason=reason.strip(), starts_on=starts,
                               valid_until=until, status=PriceRequestStatus.PENDING, requested_by_id=me.subject_id,
                               created_at=now, self_approved=False)
        offers = offers or {}
        request.lines = [PriceRequestLine(unit_id=ids[c], old_price_egp=old, new_price_egp=new,
                                          offer_action=offers[c].action if c in offers else None,
                                          offer_pct=offers[c].pct if c in offers else None,
                                          offer_price_egp=offers[c].price if c in offers else None)
                         for c, old, new in lines if new is not None]
        s.add(request)
        await s.flush()
        s.add(self._audit(me, now, "price_request.create", request,
                          after={"method": method.value, "units": len(request.lines),
                                 "starts_on": starts.isoformat(), "valid_until": until.isoformat() if until else None}))
        return request

    async def _approve(self, me: Principal, code: str, *, self_approved: bool) -> None:
        """Make it live: a new price list version from the start day; each unit's previous price ends the day before.
        Refused (and marked stale) if a price it started from is no longer the price today."""
        now = self._clock.now_utc()
        today = self._clock.today_local()
        async with self._db.session() as s:
            req = await self._locked(s, code)
            self._waiting(req)
            if not self_approved and me.role is not StaffRole.ADMIN:
                raise Forbidden("الموافقة للأدمن بس.")
            starts = today if req.method is PriceMethod.NEW_UNIT else max(req.starts_on, today)
            units = {u.id: u for u in (await s.scalars(select(Unit).where(Unit.id.in_([ln.unit_id for ln in req.lines]))
                                                      .with_for_update())).all()}
            listed = await PricingRepository(s).prices_for_units(list(units))
            for ln in req.lines:
                unit = units[ln.unit_id]
                quote = PricingService.decide(unit, listed.get(unit.id, []), today)
                now_price = quote.price_egp if quote.status is QuoteStatus.OK else None
                fresh = unit.status is UnitStatus.AVAILABLE and now_price == ln.old_price_egp
                if req.method is PriceMethod.NEW_UNIT:
                    fresh = unit.status is UnitStatus.AVAILABLE and unit.listed_at is None
                if not fresh:
                    req.status, req.decided_at = PriceRequestStatus.STALE, now
                    s.add(self._audit(me, now, "price_request.stale", req, after={"unit": unit.code}))
                    await s.commit()
                    raise Conflict(f"سعر {unit.code} اتغيّر من ساعة ما الطلب اتجهز. جهّز الطلب تاني.")
            # a price list belongs to ONE project (batch P1): a request over several projects' units makes one
            # new version in each of them
            project_of = dict((await s.execute(
                select(Unit.id, Phase.project_id).join(Building, Unit.building_id == Building.id)
                .join(Phase, Building.phase_id == Phase.id).where(Unit.id.in_(list(units))))).all())
            lists: dict[uuid.UUID, PriceList] = {}
            for project_id in dict.fromkeys(project_of[ln.unit_id] for ln in req.lines):
                version = await self._next_version(s, project_id)
                lists[project_id] = PriceList(project_id=project_id, version=version,
                                              title_ar=f"تعديل أسعار {req.code}", kind=PriceListKind.ADDENDUM,
                                              status=ApprovalStatus.ACTIVE, valid_from=starts, valid_until=None,
                                              approved_by_id=me.subject_id, approved_at=now)
                s.add(lists[project_id])
            await s.flush()
            price_list = next(iter(lists.values()))
            for ln in req.lines:
                await self._end_previous(s, ln.unit_id, starts)
                s.add(UnitPrice(price_list_id=lists[project_of[ln.unit_id]].id, unit_id=ln.unit_id,
                                price_egp=ln.new_price_egp, valid_from=None, valid_until=req.valid_until))
                if units[ln.unit_id].listed_at is None:
                    units[ln.unit_id].listed_at = now               # its first price: on the site from now
            await _apply_offer_choices(s, req.lines, today, now)
            req.status, req.decided_by_id, req.decided_at = PriceRequestStatus.APPROVED, me.subject_id, now
            req.self_approved, req.price_list_id = self_approved, price_list.id
            s.add(self._audit(me, now, "price_request.approve", req,
                              after={"version": ", ".join(pl.version for pl in lists.values()),
                                     "starts_on": starts.isoformat(), "self": self_approved}))
            await s.commit()

    @staticmethod
    async def _end_previous(s: AsyncSession, unit_id: uuid.UUID, starts: date) -> None:
        """Every approved price of the unit still in force on `starts` ends the day before (a price that hadn't
        started yet by then never starts). The rows stay: prices are never deleted."""
        rows = (await s.execute(select(UnitPrice, PriceList).join(PriceList, UnitPrice.price_list_id == PriceList.id)
                                .where(UnitPrice.unit_id == unit_id, PriceList.status == ApprovalStatus.ACTIVE)
                                .with_for_update(of=UnitPrice))).all()
        for row, pl in rows:
            lp = ListedPrice(pl, row.price_egp, row.valid_from, row.valid_until)
            if lp.starts <= starts and (lp.ends is None or lp.ends >= starts):
                row.valid_until = starts - timedelta(days=1)

    @staticmethod
    async def _next_version(s: AsyncSession, project_id: uuid.UUID) -> str:
        versions = (await s.scalars(select(PriceList.version).where(PriceList.project_id == project_id))).all()
        numbers = [int(m.group(1)) for v in versions if (m := re.fullmatch(r"v(\d+)", v))]
        return f"v{max(numbers, default=0) + 1}"

    async def _known(self, s: AsyncSession, units: list[Unit]) -> dict[uuid.UUID, _Unit]:
        ids = [u.id for u in units]
        listed = await PricingRepository(s).prices_for_units(ids)
        today = self._clock.today_local()
        favorites: dict[uuid.UUID, int] = {}
        upcoming: dict[uuid.UUID, int] = {}
        if ids:
            favorites = dict((await s.execute(
                select(Favorite.unit_id, func.count()).join(Customer, Favorite.customer_id == Customer.id)
                .where(Favorite.unit_id.in_(ids), Customer.is_synthetic.is_(False), Customer.deleted_at.is_(None))
                .group_by(Favorite.unit_id))).all())
            upcoming = {k: v for k, v in (await s.execute(
                select(Booking.unit_id, func.count()).join(ViewingSlot, Booking.slot_id == ViewingSlot.id)
                .where(Booking.unit_id.in_(ids), Booking.status == BookingStatus.BOOKED,
                       ViewingSlot.starts_at > self._clock.now_utc()).group_by(Booking.unit_id))).all()
                if k is not None}
        return {u.id: _Unit(u, listed.get(u.id, []), PricingService.decide(u, listed.get(u.id, []), today),
                            favorites.get(u.id, 0), upcoming.get(u.id, 0)) for u in units}

    def _row(self, k: _Unit, pending: PendingMark | None, today: date) -> BoardRow:
        u, q = k.unit, k.quote
        price = q.price_egp if q.status is QuoteStatus.OK else None
        ends = q.source.valid_until if q.source else None
        listed = u.listed_at is not None
        return BoardRow(
            code=u.code, type_ar=u.unit_type.name_ar, building=u.building.code, area_m2=float(u.area_m2), price=price,
            price_ar=f"{price:,}" if price else ("بيتحدّث" if listed else "لسه مالهاش سعر"),
            per_m2_ar=f"{round(price / float(u.area_m2)):,}" if price and _market(u) is not Market.RENT else None,
            until_ar=day_ar(ends) if ends else None, open_ended=price is not None and ends is None,
            expiring=price is not None and ends is not None and ends <= today + timedelta(days=EXPIRING_DAYS),
            conflict=q.status is QuoteStatus.CONFLICTING_SOURCES, listed=listed, pending=pending)

    @staticmethod
    async def _pending_marks(s: AsyncSession, unit_ids: list[uuid.UUID]) -> dict[uuid.UUID, PendingMark]:
        if not unit_ids:
            return {}
        rows = (await s.execute(select(PriceRequestLine.unit_id, PriceRequest.code, PriceRequestLine.new_price_egp)
                                .join(PriceRequest, PriceRequestLine.request_id == PriceRequest.id)
                                .where(PriceRequestLine.unit_id.in_(unit_ids),
                                       PriceRequest.status == PriceRequestStatus.PENDING))).all()
        return {uid: PendingMark(code=code, new_price_ar=f"{new:,}") for uid, code, new in rows}

    async def _pending_count(self) -> int:
        async with self._db.session() as s:
            return await s.scalar(select(func.count()).select_from(PriceRequest)
                                  .where(PriceRequest.status == PriceRequestStatus.PENDING)) or 0

    @staticmethod
    async def _locked(s: AsyncSession, code: str) -> PriceRequest:
        req = await s.scalar(select(PriceRequest).where(PriceRequest.code == code.strip().upper())
                             .options(selectinload(PriceRequest.lines)).with_for_update())
        if req is None:
            raise NotFound("الطلب ده مش موجود.")
        return req

    @staticmethod
    def _waiting(req: PriceRequest) -> None:
        if req.status is not PriceRequestStatus.PENDING:
            raise Conflict(f"الطلب ده {STATUS_AR[req.status]}.")

    @staticmethod
    async def _names(s: AsyncSession, ids: list[uuid.UUID | None]) -> dict[uuid.UUID | None, str]:
        wanted = {i for i in ids if i}
        if not wanted:
            return {}
        return dict((await s.execute(select(Staff.id, Staff.full_name).where(Staff.id.in_(wanted)))).all())

    @staticmethod
    async def _codes(s: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
        if not ids:
            return {}
        return dict((await s.execute(select(Unit.id, Unit.code).where(Unit.id.in_(set(ids))))).all())

    def _audit(self, me: Principal, now: datetime, action: str, req: PriceRequest, *,
               after: dict[str, Any] | None = None) -> AuditLog:
        return AuditLog(occurred_at=now, actor_type=ActorType.STAFF, actor_id=str(me.subject_id), action=action,
                        entity_type="price_request", entity_id=str(req.id), after={"code": req.code, **(after or {})})


# ------------------------------------------------------------------------------------------------------- helpers
def _choice_ar(action: OfferAction, pct: Decimal | None, price: int | None) -> str:
    if action is OfferAction.KEEP:
        return "العرض يفضل بنفس الشروط على السعر الجديد"
    if action is OfferAction.DROP:
        return "الوحدة تخرج من العرض"
    return f"عرض جديد: خصم {pct.normalize():f}%" if pct is not None else f"عرض جديد: سعر العرض {price or 0:,}"


async def _apply_offer_choices(s: AsyncSession, lines: list[PriceRequestLine], today: date, now: datetime) -> None:
    """What the approved change does to each unit's live offer (if it still has one)."""
    chosen = [ln for ln in lines if ln.offer_action is not None and ln.offer_action is not OfferAction.KEEP]
    if not chosen:
        return
    found = await live_offers(s, [ln.unit_id for ln in chosen], today)
    for ln in chosen:
        if ln.unit_id not in found:
            continue
        item = found[ln.unit_id][1]
        if ln.offer_action is OfferAction.DROP:
            item.removed_at = now
        else:
            item.discount_pct, item.offer_price_egp = ln.offer_pct, ln.offer_price_egp


def check_price(price: int, market: Market = Market.SALE) -> None:
    """A price in its market's range: a flat for sale (its total) or for rent (its monthly rent)."""
    low, high = PRICE_RANGE[market]
    if not low <= price <= high:
        raise ValidationFailed("الإيجار الشهري مش منطقي." if market is Market.RENT else "السعر مش منطقي.",
                               price=price)


def _market(unit: Unit) -> Market:
    """A unit loaded with `_WITH_PROJECT`: sale or rent (its prices are totals or monthly rents)."""
    return unit.building.phase.project.market


def _line(k: _Unit, old: int | None, new: int | None, problem: str | None) -> DraftLine:
    diff = round((new - old) / old * 100, 1) if old and new is not None else None
    warnings = []
    if diff is not None and abs(diff) > BIG_CHANGE_PCT:
        warnings.append(f"التغيير {abs(diff):g}%")
    if k.upcoming:
        warnings.append("عليها معاينة جاية" if k.upcoming == 1 else f"عليها {k.upcoming} معاينات جاية")
    return DraftLine(code=k.unit.code, type_ar=k.unit.unit_type.name_ar, old=old,
                     old_ar=f"{old:,}" if old else "مالهاش", new=new, new_ar=f"{new:,}" if new is not None else "—",
                     diff_pct=diff, favorites=k.favorites, upcoming=k.upcoming, warnings=warnings, problem=problem)


def _matches(r: BoardRow, view: BoardView) -> bool:
    return {"expiring": r.expiring, "pending": r.pending is not None, "unpriced": not r.listed,
            "conflict": r.conflict}.get(view, True)


def _validity_ar(until: date | None) -> str:
    return "مفتوحة" if until is None else f"لحد {day_ar(until)}"


def _summary(r: PriceRequest, codes: dict[uuid.UUID, str]) -> str:
    n = len(r.lines)
    first = codes.get(r.lines[0].unit_id, "") if r.lines else ""
    who = first if n == 1 else ("وحدتين" if n == 2 else f"{n} وحدات" if n <= 10 else f"{n} وحدة")
    if r.method is PriceMethod.NEW_UNIT:
        return f"وحدة جديدة {first}"
    if r.method is PriceMethod.PERCENT and r.percent is not None:
        amount = f"{abs(r.percent).normalize():f}"
        return f"{who} · {'زيادة' if r.percent > 0 else 'تخفيض'} {amount}%"
    if r.method is PriceMethod.RENEW:
        return f"{who} · تجديد"
    return f"{who} · سعر جديد"

