"""The admin's "المؤشرات" (batch D1): the whole system on one page — what sold, what is left, who is coming, what
they want, how Daleel and the team are doing — and on top, the few things worth knowing right now.

    period      النهارده · آخر 7 أيام · آخر 30 يوم · آخر 90 يوم · الشهر ده (Cairo days); every number is compared with
                the period just before it, of the same length
    kpis        8 headline numbers, each with its change and a day-by-day line
    headlines   "خلاصة الخلاصة": short sentences worked out from the numbers below by fixed rules (never written by a
                model, so never a number that isn't there), ordered by how much they matter, each with where to act
    sections    sales · inventory · customers and demand · Daleel · team and service
Every number is a count, a sum or a median of rows the system recorded — nothing estimated. A sale is the moment
staff changed a unit to مباع / محجوز (the audit trail keeps it); its value is the unit's last approved price.
"""
from __future__ import annotations

import statistics
import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from contextlib import suppress
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from daleel.core.clock import Clock
from daleel.db.models import (
    AuditLog,
    Booking,
    Building,
    Conversation,
    Customer,
    Favorite,
    HandoffTicket,
    InteractionEvent,
    Lead,
    LeadPreference,
    LeadScore,
    Message,
    ModelVersion,
    Offer,
    OfferRecipient,
    PriceList,
    PriceRequest,
    Project,
    Reminder,
    Staff,
    SupportMessage,
    SupportThread,
    ToolCall,
    Unit,
    UnitPrice,
    UnitType,
)
from daleel.db.session import Database
from daleel.domain.enums import (
    ApprovalStatus,
    BookingStatus,
    Channel,
    HandoffReason,
    InteractionKind,
    Market,
    MessageRole,
    ModelKind,
    PreferenceField,
    PreferenceStatus,
    PriceRequestStatus,
    ReminderStatus,
    SupportAuthor,
    TicketOutcome,
    TicketStatus,
    UnitStatus,
)
from daleel.services.pricing import PricingService

Period = Literal["today", "7d", "30d", "90d", "month"]
PERIOD_AR: dict[str, str] = {"today": "النهارده", "7d": "آخر 7 أيام", "30d": "آخر 30 يوم", "90d": "آخر 90 يوم",
                             "month": "الشهر ده"}
Tone = Literal["good", "watch", "info"]

REASON_AR: dict[HandoffReason, str] = {
    HandoffReason.HOT_LEAD: "عميل ساخن", HandoffReason.HUMAN_REQUESTED: "طلب يكلم حد",
    HandoffReason.COMPLAINT: "شكوى", HandoffReason.DISCOUNT_REQUEST: "طلب خصم",
    HandoffReason.LEGAL_QUESTION: "سؤال قانوني", HandoffReason.PRICE_CONFLICT: "تعارض في السعر",
    HandoffReason.NO_SOURCE: "مفيش إجابة في المستندات", HandoffReason.DATA_DELETION: "مسح بياناته",
}
MARKET_AR: dict[Market, str] = {Market.SALE: "تمليك", Market.RENT: "إيجار", Market.LAND: "أراضي"}
CHANNEL_AR: dict[str, str] = {"web": "الموقع", "voice": "صوت", "whatsapp": "واتساب", "email": "إيميل"}
TOOL_AR: dict[str, str] = {
    "search_units": "بحث في الوحدات", "get_unit": "تفاصيل وحدة", "quote_price": "أسعار", "get_price": "أسعار",
    "payment_plans": "خطط السداد", "search_documents": "المستندات", "ask_documents": "المستندات",
    "book_viewing": "حجز معاينة", "available_slots": "مواعيد المعاينة", "open_ticket": "تحويل للفريق",
    "save_preferences": "تفضيلات العميل", "compare_units": "مقارنة وحدات",
}
FILTER_AR: dict[str, str] = {
    "type": "النوع", "phase": "المرحلة", "view": "الفيو", "finishing": "التشطيب", "sort": "الترتيب",
    "price_min": "أقل سعر", "price_max": "أعلى سعر", "area_min": "أقل مساحة", "area_max": "أعلى مساحة",
    "floor_min": "الدور من", "floor_max": "الدور لحد", "garden": "بجنينة", "ready": "جاهزة للاستلام",
}
BUDGETS = [(0, 5_000_000, "أقل من 5 مليون"), (5_000_000, 7_000_000, "5 لـ 7 مليون"),
           (7_000_000, 10_000_000, "7 لـ 10 مليون"), (10_000_000, 15_000_000, "10 لـ 15 مليون"),
           (15_000_000, 10**12, "أكتر من 15 مليون")]
STALE_DAYS = 60                         # listed this long with little interest: worth an offer
TOP = 10
UNIT_WORDS = ("وحدة", "وحدتين", "وحدات", "وحدة")
CUSTOMER_WORDS = ("عميل", "عميلين", "عملاء", "عميل")
REQUEST_WORDS = ("طلب", "طلبين", "طلبات", "طلب")
PRICE_REQUEST_WORDS = ("طلب أسعار", "طلبين أسعار", "طلبات أسعار", "طلب أسعار")
Rows = Sequence[Any]


def count_ar(n: int, words: tuple[str, str, str, str]) -> str:
    """How people say a count: وحدة · وحدتين · 5 وحدات · 12 وحدة."""
    one, two, few, many = words
    if n == 1:
        return one
    if n == 2:
        return two
    return f"{n} {few if 3 <= n <= 10 else many}"


def times_ar(n: int) -> str:
    return "مرة" if n == 1 else "مرتين" if n == 2 else f"{n} {'مرات' if 3 <= n <= 10 else 'مرة'}"


def building_ar(code: str) -> str:
    return "التاون هاوس" if code == "T" else f"عمارة {code}"


class Sale(NamedTuple):
    """A unit staff marked محجوزة / مباعة, from the audit trail."""
    sold: bool
    unit: uuid.UUID
    at: datetime
    customer: str | None


# ------------------------------------------------------------------------------------------------ output
class Kpi(BaseModel):
    key: str
    label_ar: str
    value: float
    unit_ar: str | None = None
    money: bool = False
    delta_pct: float | None = None      # vs the period before (None: nothing to compare with)
    good_when_up: bool = True
    spark: list[float]                  # day by day over the period (the last 7 days for "today")
    hint_ar: str | None = None


class Headline(BaseModel):
    tone: Tone
    text_ar: str
    link: str | None = None             # where in the dashboard to act on it
    weight: float


class DayPoint(BaseModel):
    day: date
    values: dict[str, float]


class Slice(BaseModel):
    key: str
    label_ar: str
    count: int
    value: float = 0.0                  # money where it means money (EGP), else a share or 0


class StockRow(BaseModel):
    key: str
    label_ar: str
    group_ar: str
    available: int
    reserved: int
    sold: int


class Progress(BaseModel):
    key: str
    label_ar: str
    total: int
    taken: int                          # sold + reserved (rented for a rental)
    construction_pct: int | None = None


class DemandRow(BaseModel):
    key: str
    label_ar: str
    demand: int                         # customers asking for it
    supply: int                         # units available now


class UnitInterest(BaseModel):
    code: str
    label_ar: str
    status: UnitStatus
    views: int
    favorites: int
    asks: int
    score: float


class StaleUnit(BaseModel):
    code: str
    label_ar: str
    days_listed: int
    views: int


class HotCustomer(BaseModel):
    customer_id: uuid.UUID
    name: str
    score: float                        # the rules' points, or the model's probability × 100
    signals_ar: list[str]               # the rules' signals, or the model's reasons (from its SHAP values)
    last_seen: datetime | None
    probability: float | None = None    # from the ML lead score (batch L3)


class Funnel(BaseModel):
    steps: list[Slice]
    worst_from: str | None
    worst_to: str | None
    worst_drop_pct: float | None


class SalesOut(BaseModel):
    daily: list[DayPoint]               # sold, reserved, value
    by_type: list[Slice]
    by_phase: list[Progress]
    sold_m2_egp: float | None           # average price per m² of the units sold in the period
    available_m2_egp: float | None      # … of the units available now
    per_month: float                    # sold + reserved per 30 days, over the last 90
    months_left: float | None           # the sale stock left at that pace


class InventoryOut(BaseModel):
    buildings: list[StockRow]
    markets: list[StockRow]
    available_value_egp: float
    price_updating: int                 # available units whose price ended: hidden prices
    price_requests_pending: int
    stale: list[StaleUnit]


class CustomersOut(BaseModel):
    funnel: Funnel
    daily_new: list[DayPoint]
    channels: list[Slice]
    demand_types: list[DemandRow]
    demand_budgets: list[DemandRow]
    filters: list[Slice]
    top_units: list[UnitInterest]
    cold_units: list[UnitInterest]
    hot: list[HotCustomer]
    hot_source: Literal["model", "rules"] = "rules"   # the ML lead score once it has scored, else clear signals


class AgentOut(BaseModel):
    daily: list[DayPoint]               # conversations, messages
    conversations: int
    messages_per_conversation: float | None
    handoff_rate_pct: float | None
    reasons: list[Slice]
    tools: list[Slice]
    no_source: int
    led_to_viewing: int                 # conversations whose customer booked a viewing in the period
    voice_messages: int
    median_reply_s: float | None


class TeamOut(BaseModel):
    open_requests: int
    late_requests: int
    median_claim_min: float | None
    closed: int
    agreed: int
    viewings: list[DayPoint]            # attended, no_show
    support_threads: int
    support_waiting: int
    support_first_reply_min: float | None
    offers_sent: int
    offer_recipients: int
    offer_clicks: int
    overdue_reminders: int
    leaders: list[Slice]                # staff by requests closed in the period


class InsightsOut(BaseModel):
    period: str
    period_ar: str
    since: datetime
    until: datetime
    generated_at: datetime
    demo: bool                          # the simulated customers are counted in (scripts/simulate_customers.py)
    has_demo: bool                      # there are simulated customers to count in
    kpis: list[Kpi]
    headlines: list[Headline]
    sales: SalesOut
    inventory: InventoryOut
    customers: CustomersOut
    agent: AgentOut
    team: TeamOut


# ------------------------------------------------------------------------------------------------ the desk
class Window(BaseModel):
    since: datetime
    until: datetime
    prev_since: datetime
    days: list[date]                    # the days the lines are drawn over


class InsightsDesk:
    def __init__(self, db: Database, clock: Clock, pricing: PricingService) -> None:
        self._db = db
        self._clock = clock
        self._pricing = pricing

    def window(self, period: Period) -> Window:
        tz = self._clock.tz
        now = self._clock.now_utc()
        today = self._clock.today_local()
        if period == "today":
            start = today
        elif period == "month":
            start = today.replace(day=1)
        else:
            start = today - timedelta(days=int(period[:-1]) - 1)
        since = datetime.combine(start, time.min, tz)
        span = now - since
        line_from = min(start, today - timedelta(days=6))           # at least a week of line
        days = [line_from + timedelta(days=i) for i in range((today - line_from).days + 1)]
        return Window(since=since, until=now, prev_since=since - span, days=days)

    async def overview(self, period: Period, demo: bool = False) -> InsightsOut:
        w = self.window(period)
        tz = self._clock.tz
        now = w.until
        line_since = datetime.combine(w.days[0], time.min, tz)
        early = min(line_since, w.prev_since)

        async with self._db.session() as s:
            projects = {p.id: p for p in await s.scalars(select(Project).options(selectinload(Project.phases)))}
            units = list(await s.scalars(
                select(Unit).where(Unit.listed_at.is_not(None))
                .options(selectinload(Unit.building).selectinload(Building.phase), selectinload(Unit.unit_type))))
            types = {t.code: t.name_ar for t in await s.scalars(select(UnitType))}
            status_log = list(await s.scalars(select(AuditLog).where(
                AuditLog.action == "unit.status", AuditLog.occurred_at >= min(early, now - timedelta(days=90)))))
            price_rows = (await s.execute(
                select(UnitPrice.unit_id, UnitPrice.price_egp, PriceList.valid_from)
                .join(PriceList, PriceList.id == UnitPrice.price_list_id)
                .where(PriceList.status == ApprovalStatus.ACTIVE))).all()
            customers = (await s.execute(
                select(Customer.id, Customer.full_name, Customer.created_at, Customer.is_guest, Customer.is_synthetic)
                .where(Customer.deleted_at.is_(None)))).all()
            leads = (await s.execute(select(Lead.id, Lead.customer_id))).all()
            convs = (await s.execute(select(Conversation.id, Conversation.lead_id, Conversation.channel,
                                            Conversation.created_at))).all()
            msgs = (await s.execute(
                select(Message.conversation_id, Message.role, Message.created_at, Message.latency_ms)
                .where(Message.created_at >= early))).all()
            tools = (await s.execute(
                select(ToolCall.tool, Message.conversation_id).join(Message, Message.id == ToolCall.message_id)
                .where(Message.created_at >= w.since))).all()
            tickets = list(await s.scalars(select(HandoffTicket)))
            bookings = (await s.execute(
                select(Booking.lead_id, Booking.status, Booking.created_at, Booking.marked_at, Booking.unit_id)
                .where(Booking.created_at >= early))).all()
            upcoming = set(await s.scalars(select(Booking.lead_id).where(Booking.status == BookingStatus.BOOKED)))
            events = (await s.execute(
                select(InteractionEvent.customer_id, InteractionEvent.unit_id, InteractionEvent.kind,
                       InteractionEvent.context, InteractionEvent.occurred_at)
                .where(InteractionEvent.occurred_at >= early,
                       InteractionEvent.kind.in_((InteractionKind.VIEW, InteractionKind.CLICK, InteractionKind.FAVORITE,
                                                  InteractionKind.ASK_DALEEL, InteractionKind.FILTER))))).all()
            favorites = (await s.execute(select(Favorite.customer_id, Favorite.unit_id, Favorite.created_at))).all()
            prefs = (await s.execute(
                select(LeadPreference.lead_id, LeadPreference.field, LeadPreference.value, LeadPreference.updated_at)
                .where(LeadPreference.field.in_((PreferenceField.UNIT_TYPE, PreferenceField.BUDGET_TOTAL,
                                                 PreferenceField.PURCHASE_TIMELINE)),
                       LeadPreference.status.in_((PreferenceStatus.STATED, PreferenceStatus.INFERRED))))).all()
            pending_prices = await s.scalar(select(func.count()).select_from(PriceRequest).where(
                PriceRequest.status == PriceRequestStatus.PENDING)) or 0
            threads = list(await s.scalars(select(SupportThread)))
            support_msgs = (await s.execute(
                select(SupportMessage.thread_id, SupportMessage.author, SupportMessage.created_at)
                .where(SupportMessage.created_at >= w.since).order_by(SupportMessage.id))).all()
            offers = list(await s.scalars(select(Offer).where(Offer.created_at >= w.since)))
            recipients = (await s.execute(
                select(OfferRecipient.sent_at, OfferRecipient.clicked_at)
                .where(OfferRecipient.sent_at >= w.since))).all()
            overdue = await s.scalar(select(func.count()).select_from(Reminder).where(
                Reminder.status == ReminderStatus.OPEN, Reminder.due_at < now)) or 0
            staff = {m.id: m.full_name for m in await s.scalars(select(Staff))}

        quotes = await self._pricing.quotes_for([u for u in units if u.status is UnitStatus.AVAILABLE])

        # ---------------------------------------------------------------- shared lookups
        by_id = {u.id: u for u in units}
        last_price: dict[uuid.UUID, int] = {}
        for uid, price, _ in sorted(price_rows, key=lambda r: r[2]):
            last_price[uid] = price
        market_of = {u.id: projects[u.building.phase.project_id].market for u in units}
        synthetic = {c[0] for c in customers if c[4]}
        if not demo:                    # like every staff screen: simulated customers are not customers
            customers = [c for c in customers if not c[4]]
            leads = [x for x in leads if x[1] not in synthetic]
            kept = {x[0] for x in leads}
            convs = [cv for cv in convs if cv[1] in kept]
            kept_convs = {cv[0] for cv in convs}
            msgs = [m for m in msgs if m[0] in kept_convs]
            tools = [t for t in tools if t[1] in kept_convs]
            events = [e for e in events if e[0] not in synthetic]
            favorites = [f for f in favorites if f[0] not in synthetic]
            prefs = [x for x in prefs if x[0] in kept]
        lead_customer = dict(leads)
        guests = {c[0] for c in customers if c[3]}
        name_of = {c[0]: c[1] for c in customers}

        def in_now(t: datetime | None) -> bool:
            return t is not None and t >= w.since

        def in_prev(t: datetime | None) -> bool:
            return t is not None and w.prev_since <= t < w.since

        def pct(cur: float, prev: float) -> float | None:
            return None if prev == 0 else round((cur - prev) / prev * 100, 1)

        def series(points: list[tuple[datetime, float]]) -> dict[date, float]:
            out: dict[date, float] = defaultdict(float)
            for t, v in points:
                out[t.astimezone(tz).date()] += v
            return out

        def spark(points: dict[date, float]) -> list[float]:
            return [round(points.get(d, 0.0), 2) for d in w.days]

        def label(u: Unit) -> str:
            return f"{u.code} · {types.get(u.unit_type_code, u.unit_type_code.value)}"

        # ---------------------------------------------------------------- sales (from the audit trail)
        taken_log: list[Sale] = []
        for row in status_log:
            after = row.after or {}
            uid = uuid.UUID(row.entity_id)
            if after.get("status") in ("sold", "reserved") and uid in by_id:
                taken_log.append(Sale(after["status"] == "sold", uid, row.occurred_at, after.get("customer")))
        sales_now = [x for x in taken_log if in_now(x.at)]
        sales_prev = [x for x in taken_log if in_prev(x.at)]

        def worth(rows: list[Sale]) -> int:
            return sum(last_price.get(x.unit, 0) for x in rows if x.sold and market_of[x.unit] is Market.SALE)

        value_now, value_prev = worth(sales_now), worth(sales_prev)
        sold_now = sum(x.sold for x in sales_now)
        sold_prev = sum(x.sold for x in sales_prev)
        reserved_now = len(sales_now) - sold_now
        reserved_prev = len(sales_prev) - sold_prev
        line_sales = [x for x in taken_log if x.at >= line_since]
        sold_day = series([(x.at, 1.0) for x in line_sales if x.sold])
        res_day = series([(x.at, 1.0) for x in line_sales if not x.sold])
        val_day = series([(x.at, float(last_price.get(x.unit, 0))) for x in line_sales
                          if x.sold and market_of[x.unit] is Market.SALE])
        sales_daily = [DayPoint(day=d, values={"sold": sold_day.get(d, 0), "reserved": res_day.get(d, 0),
                                               "value": val_day.get(d, 0)}) for d in w.days]
        type_count: Counter[str] = Counter()
        type_value: Counter[str] = Counter()
        for x in sales_now:
            u = by_id[x.unit]
            type_count[u.unit_type_code.value] += 1
            if x.sold:
                type_value[u.unit_type_code.value] += last_price.get(x.unit, 0)
        by_type = [Slice(key=k, label_ar=types.get(k, k), count=n, value=float(type_value[k]))  # type: ignore[call-overload]
                   for k, n in type_count.most_common()]
        sale_stock = [u for u in units if market_of[u.id] is Market.SALE]
        phase_rows: dict[uuid.UUID, list[Unit]] = defaultdict(list)
        for u in sale_stock:
            phase_rows[u.building.phase_id].append(u)
        by_phase = []
        for us in phase_rows.values():
            ph = us[0].building.phase
            by_phase.append(Progress(key=f"{projects[ph.project_id].code}-{ph.code}",
                                     label_ar=f"{projects[ph.project_id].name_ar} · {ph.name_ar}", total=len(us),
                                     taken=sum(1 for u in us if u.status is not UnitStatus.AVAILABLE),
                                     construction_pct=ph.construction_pct))
        by_phase.sort(key=lambda p: p.key)
        by_code = {u.code: u for u in units}
        sold_m2 = [last_price[x.unit] / float(by_id[x.unit].area_m2) for x in sales_now
                   if x.sold and x.unit in last_price and market_of[x.unit] is Market.SALE]
        avail_m2 = [q.price_egp / float(by_code[code].area_m2) for code, q in quotes.items()
                    if q.price_egp and code in by_code and market_of[by_code[code].id] is Market.SALE]
        last90 = {x.unit for x in taken_log if x.at >= now - timedelta(days=90)
                  and market_of[x.unit] is Market.SALE}         # a unit reserved then sold counts once
        per_month = round(len(last90) / 3, 1)
        left = sum(1 for u in sale_stock if u.status is UnitStatus.AVAILABLE)
        sales = SalesOut(daily=sales_daily, by_type=by_type, by_phase=by_phase,
                         sold_m2_egp=round(statistics.mean(sold_m2)) if sold_m2 else None,
                         available_m2_egp=round(statistics.mean(avail_m2)) if avail_m2 else None,
                         per_month=per_month, months_left=round(left / per_month, 1) if per_month else None)

        # ---------------------------------------------------------------- inventory
        rows: dict[str, StockRow] = {}
        for u in units:
            ph = u.building.phase
            p = projects[ph.project_id]
            key = f"{p.code}-{u.building.code}"
            row_ = rows.setdefault(key, StockRow(key=key, label_ar=building_ar(u.building.code), group_ar=p.name_ar,
                                                 available=0, reserved=0, sold=0))
            setattr(row_, u.status.value, getattr(row_, u.status.value) + 1)
        markets: dict[Market, StockRow] = {}
        for u in units:
            m = market_of[u.id]
            mrow = markets.setdefault(m, StockRow(key=m.value, label_ar=MARKET_AR[m], group_ar="", available=0,
                                                  reserved=0, sold=0))
            setattr(mrow, u.status.value, getattr(mrow, u.status.value) + 1)
        views_all = Counter(e[1] for e in events if e[2] in (InteractionKind.VIEW, InteractionKind.CLICK) and e[1])
        available = [u for u in units if u.status is UnitStatus.AVAILABLE]
        price_updating = sum(1 for u in available if u.code not in quotes or quotes[u.code].price_egp is None)
        stale = sorted((StaleUnit(code=u.code, label_ar=label(u),
                                  days_listed=(now - u.listed_at).days if u.listed_at else 0, views=views_all[u.id])
                        for u in available if u.listed_at and (now - u.listed_at).days >= STALE_DAYS
                        and views_all[u.id] < 3), key=lambda x: (-x.days_listed, x.views))[:TOP]
        inventory = InventoryOut(
            buildings=sorted(rows.values(), key=lambda b: (b.group_ar, b.label_ar)), markets=list(markets.values()),
            available_value_egp=float(sum(q.price_egp or 0 for q in quotes.values())),
            price_updating=price_updating, price_requests_pending=pending_prices, stale=stale)

        # ---------------------------------------------------------------- customers
        real = [c for c in customers if not c[3]]
        new_now = [c for c in real if in_now(c[2])]
        new_prev = [c for c in real if in_prev(c[2])]
        new_day = series([(c[2], 1.0) for c in real if c[2] >= line_since])
        cohort = {c[0] for c in new_now}
        lead_conv = {cv[1] for cv in convs}
        chatted = {lead_customer[x] for x in lead_conv if x in lead_customer} & cohort
        opened = {e[0] for e in events if e[2] in (InteractionKind.VIEW, InteractionKind.CLICK)} & cohort
        booked = {lead_customer.get(b[0]) for b in bookings} & cohort
        attended = {lead_customer.get(b[0]) for b in bookings if b[1] is BookingStatus.COMPLETED} & cohort
        buyers = {uuid.UUID(x.customer) for x in taken_log if x.customer} & cohort
        # whose viewing day already came (attended or not): the only ones who could have attended
        came_due = {lead_customer.get(b[0]) for b in bookings
                    if b[1] in (BookingStatus.COMPLETED, BookingStatus.NO_SHOW)} & cohort
        steps = [Slice(key="signed_up", label_ar="سجّل", count=len(cohort)),
                 Slice(key="engaged", label_ar="اتفرج أو سأل دليل", count=len(opened | chatted)),
                 Slice(key="booked", label_ar="حجز معاينة", count=len(booked)),
                 Slice(key="attended", label_ar="حضر", count=len(attended)),
                 Slice(key="bought", label_ar="حجز أو اشترى", count=len(buyers))]
        worst = None
        for a, b in pairwise(steps):
            start = len(came_due) if b.key == "attended" else a.count     # an upcoming viewing is not a drop
            if start >= 3:
                drop = (start - b.count) / start * 100
                if worst is None or drop > worst[2]:
                    worst = (a, b, drop)
        funnel = Funnel(steps=steps, worst_from=worst[0].label_ar if worst else None,
                        worst_to=worst[1].label_ar if worst else None,
                        worst_drop_pct=round(worst[2], 1) if worst else None)
        channels = Counter(cv[2].value for cv in convs if in_now(cv[3]))
        lead_type: dict[uuid.UUID, str] = {}
        lead_budget: dict[uuid.UUID, int] = {}
        lead_timeline: dict[uuid.UUID, float] = {}
        for lead_id, field, value, _ in prefs:
            if not value:
                continue
            if field is PreferenceField.UNIT_TYPE:
                lead_type[lead_id] = value
            elif field is PreferenceField.BUDGET_TOTAL:
                with suppress(ValueError):
                    lead_budget[lead_id] = int(float(value))
            elif field is PreferenceField.PURCHASE_TIMELINE:
                with suppress(ValueError):
                    lead_timeline[lead_id] = float(value)
        supply_type = Counter(u.unit_type_code.value for u in available)
        demand_type = Counter(lead_type.values())
        demand_types = sorted((DemandRow(key=k, label_ar=types.get(k, k), demand=demand_type[k],  # type: ignore[call-overload]
                                         supply=supply_type[k])
                               for k in set(supply_type) | set(demand_type)), key=lambda d: -d.demand)
        avail_prices = [q.price_egp for q in quotes.values() if q.price_egp]
        demand_budgets = [DemandRow(key=str(lo), label_ar=lab,
                                    demand=sum(1 for b in lead_budget.values() if lo <= b < hi),
                                    supply=sum(1 for p in avail_prices if lo <= p < hi)) for lo, hi, lab in BUDGETS]
        filter_keys: Counter[str] = Counter()
        for e in events:
            if e[2] is InteractionKind.FILTER and in_now(e[4]) and e[3]:
                for k in e[3]:
                    if k in FILTER_AR:
                        filter_keys[k] += 1
        filters = [Slice(key=k, label_ar=FILTER_AR[k], count=n) for k, n in filter_keys.most_common(8)]
        views = Counter(e[1] for e in events if e[2] in (InteractionKind.VIEW, InteractionKind.CLICK)
                        and e[1] and in_now(e[4]))
        asks = Counter(e[1] for e in events if e[2] is InteractionKind.ASK_DALEEL and e[1] and in_now(e[4]))
        favs = Counter(f[1] for f in favorites if in_now(f[2]))
        interest = []
        for u in units:
            score = views[u.id] + 3 * favs[u.id] + 4 * asks[u.id]
            interest.append(UnitInterest(code=u.code, label_ar=label(u), status=u.status, views=views[u.id],
                                         favorites=favs[u.id], asks=asks[u.id], score=float(score)))
        top_units = [i for i in sorted(interest, key=lambda i: -i.score) if i.score > 0][:TOP]
        cold_units = sorted((i for i in interest if i.status is UnitStatus.AVAILABLE),
                            key=lambda i: (i.score, i.code))[:TOP]
        hot_source: Literal["model", "rules"] = "rules"
        if (scored := await self._model_hot(set(name_of) - guests, name_of)):
            hot, hot_source = scored, "model"
        else:
            hot = self._hot(events, favorites, upcoming, lead_customer, lead_timeline, msgs, convs, name_of,
                            guests, w.since)
        customers_out = CustomersOut(
            funnel=funnel, daily_new=[DayPoint(day=d, values={"new": new_day.get(d, 0)}) for d in w.days],
            channels=[Slice(key=k, label_ar=CHANNEL_AR.get(k, k), count=n) for k, n in channels.most_common()],
            demand_types=demand_types, demand_budgets=demand_budgets, filters=filters, top_units=top_units,
            cold_units=cold_units, hot=hot, hot_source=hot_source)

        # ---------------------------------------------------------------- Daleel
        conv_now = [cv for cv in convs if in_now(cv[3])]
        conv_prev = [cv for cv in convs if in_prev(cv[3])]
        conv_day = series([(cv[3], 1.0) for cv in convs if cv[3] >= line_since])
        msg_day = series([(m[2], 1.0) for m in msgs if m[1] is MessageRole.CUSTOMER and m[2] >= line_since])
        cust_msgs_now = [m for m in msgs if m[1] is MessageRole.CUSTOMER and in_now(m[2])]
        conv_with_msgs = {m[0] for m in cust_msgs_now}
        latencies = [m[3] for m in msgs if m[1] is MessageRole.ASSISTANT and in_now(m[2]) and m[3]]
        tickets_now = [t for t in tickets if in_now(t.created_at)]
        tickets_prev = [t for t in tickets if in_prev(t.created_at)]
        reasons = Counter(t.reason for t in tickets_now)
        conv_leads_now = {cv[1] for cv in conv_now}
        handoff_leads = {t.lead_id for t in tickets_now if t.reason is not HandoffReason.HOT_LEAD}
        tool_counts = Counter(TOOL_AR.get(t[0], t[0]) for t in tools)
        booked_leads_now = {b[0] for b in bookings if in_now(b[2])}
        agent = AgentOut(
            daily=[DayPoint(day=d, values={"conversations": conv_day.get(d, 0), "messages": msg_day.get(d, 0)})
                   for d in w.days],
            conversations=len(conv_now),
            messages_per_conversation=round(len(cust_msgs_now) / len(conv_with_msgs), 1) if conv_with_msgs else None,
            handoff_rate_pct=round(len(handoff_leads & conv_leads_now) / len(conv_leads_now) * 100, 1)
            if conv_leads_now else None,
            reasons=[Slice(key=r.value, label_ar=REASON_AR[r], count=n,
                           value=round(n / max(1, len(tickets_now)) * 100, 1)) for r, n in reasons.most_common()],
            tools=[Slice(key=k, label_ar=k, count=n) for k, n in tool_counts.most_common(8)],
            no_source=reasons.get(HandoffReason.NO_SOURCE, 0),
            led_to_viewing=len(conv_leads_now & booked_leads_now),
            voice_messages=sum(1 for cv in conv_now if cv[2] is Channel.VOICE),
            median_reply_s=round(statistics.median(latencies) / 1000, 1) if latencies else None)

        # ---------------------------------------------------------------- team and service
        open_t = [t for t in tickets if t.status in (TicketStatus.OPEN, TicketStatus.ASSIGNED)]
        late_t = [t for t in open_t if t.claimed_at is None and t.sla_due_at < now]
        claim_min = [(t.claimed_at - t.created_at).total_seconds() / 60 for t in tickets
                     if t.claimed_at and in_now(t.claimed_at)]
        closed = [t for t in tickets if in_now(t.resolved_at)]
        att_day = series([(b[3], 1.0) for b in bookings if b[1] is BookingStatus.COMPLETED and b[3]
                          and b[3] >= line_since])
        ns_day = series([(b[3], 1.0) for b in bookings
                         if b[1] is BookingStatus.NO_SHOW and b[3] and b[3] >= line_since])
        first_reply: list[float] = []
        waiting_since: dict[uuid.UUID, datetime] = {}
        for tid, author, at in support_msgs:
            if author is SupportAuthor.CUSTOMER:
                waiting_since.setdefault(tid, at)
            elif tid in waiting_since:
                first_reply.append((at - waiting_since.pop(tid)).total_seconds() / 60)
        leaders = Counter(t.resolved_by_id for t in closed if t.resolved_by_id)
        team = TeamOut(
            open_requests=len(open_t), late_requests=len(late_t),
            median_claim_min=round(statistics.median(claim_min), 1) if claim_min else None,
            closed=len(closed), agreed=sum(1 for t in closed if t.outcome is TicketOutcome.AGREED),
            viewings=[DayPoint(day=d, values={"attended": att_day.get(d, 0), "no_show": ns_day.get(d, 0)})
                      for d in w.days],
            support_threads=sum(1 for t in threads if in_now(t.last_message_at)),
            support_waiting=sum(1 for t in threads if t.waiting_since is not None and t.closed_at is None),
            support_first_reply_min=round(statistics.median(first_reply), 1) if first_reply else None,
            offers_sent=len(offers), offer_recipients=len(recipients),
            offer_clicks=sum(1 for r in recipients if r[1] is not None), overdue_reminders=overdue,
            leaders=[Slice(key=str(sid), label_ar=staff.get(sid, "—"), count=n) for sid, n in leaders.most_common(5)])

        # ---------------------------------------------------------------- kpis
        today_upcoming = sum(1 for b in bookings if b[1] is BookingStatus.BOOKED)
        attended_now = sum(1 for b in bookings if b[1] is BookingStatus.COMPLETED and in_now(b[3]))
        kpis = [
            Kpi(key="sold", label_ar="المبيعات", value=sold_now, unit_ar="وحدة", delta_pct=pct(sold_now, sold_prev),
                spark=spark(sold_day), hint_ar=f"{reserved_now} محجوزة كمان"),
            Kpi(key="sales_value", label_ar="قيمة المبيعات", value=value_now, money=True,
                delta_pct=pct(value_now, value_prev), spark=spark(val_day)),
            Kpi(key="reserved", label_ar="الحجوزات", value=reserved_now, unit_ar="وحدة",
                delta_pct=pct(reserved_now, reserved_prev), spark=spark(res_day)),
            Kpi(key="new_customers", label_ar="عملاء جدد", value=len(new_now),
                delta_pct=pct(len(new_now), len(new_prev)), spark=spark(new_day),
                hint_ar=f"{len(chatted)} منهم كلموا دليل"),
            Kpi(key="conversations", label_ar="محادثات دليل", value=len(conv_now),
                delta_pct=pct(len(conv_now), len(conv_prev)), spark=spark(conv_day),
                hint_ar=f"اتحوّل للفريق {agent.handoff_rate_pct:g}%" if agent.handoff_rate_pct is not None else None),
            Kpi(key="open_requests", label_ar="طلبات مفتوحة", value=len(open_t), good_when_up=False,
                delta_pct=pct(len(tickets_now), len(tickets_prev)),
                spark=spark(series([(t.created_at, 1.0) for t in tickets if t.created_at >= line_since])),
                hint_ar=f"{len(late_t)} متأخرة" if late_t else "مفيش متأخر"),
            Kpi(key="viewings", label_ar="معاينات جاية", value=today_upcoming,
                spark=spark(series([(b[2], 1.0) for b in bookings if b[2] >= line_since])),
                hint_ar=f"حضر {attended_now} في الفترة"),
            Kpi(key="stock_value", label_ar="قيمة المتاح", value=inventory.available_value_egp, money=True,
                spark=[], hint_ar=f"{len(available)} وحدة متاحة"),
        ]

        headlines = self._headlines(sales, inventory, customers_out, agent, team, sold_now, sold_prev, sales_now,
                                    by_id)
        return InsightsOut(period=period, period_ar=PERIOD_AR[period], since=w.since, until=now, generated_at=now,
                           demo=demo, has_demo=bool(synthetic),
                           kpis=kpis, headlines=headlines, sales=sales, inventory=inventory, customers=customers_out,
                           agent=agent, team=team)

    # ============================================================ hot customers
    async def _model_hot(self, allowed: set[uuid.UUID], name_of: dict[uuid.UUID, str]) -> list[HotCustomer]:
        """The ML lead score's likeliest customers (their latest score from the active version, scored in the last
        two days), with the model's reasons. Empty: no active version has scored (then the rules decide)."""
        since = self._clock.now_utc() - timedelta(days=2)
        async with self._db.session() as s:
            active = await s.scalar(select(ModelVersion.id).where(ModelVersion.kind == ModelKind.LEAD_SCORE,
                                                                  ModelVersion.is_active.is_(True)))
            if active is None:
                return []
            latest = (select(LeadScore.lead_id, func.max(LeadScore.scored_at).label("at"))
                      .where(LeadScore.scored_at >= since).group_by(LeadScore.lead_id).subquery())
            rows = (await s.execute(
                select(Lead.customer_id, LeadScore.probability, LeadScore.explanation, LeadScore.scored_at)
                .join(latest, (latest.c.lead_id == LeadScore.lead_id) & (latest.c.at == LeadScore.scored_at))
                .join(Lead, Lead.id == LeadScore.lead_id)
                .where(LeadScore.model_version_id == active)
                .order_by(LeadScore.probability.desc()))).all()
        out: list[HotCustomer] = []
        for customer, p, expl, at in rows:
            if customer not in allowed or any(h.customer_id == customer for h in out):
                continue
            out.append(HotCustomer(customer_id=customer, name=name_of[customer], score=round(float(p) * 100, 1),
                                   signals_ar=list((expl or {}).get("for", []))[:4], last_seen=at,
                                   probability=float(p)))
            if len(out) == TOP:
                break
        return out

    @staticmethod
    def _hot(events: Rows, favorites: Rows, upcoming: set[uuid.UUID], lead_customer: dict[uuid.UUID, uuid.UUID],
             lead_timeline: dict[uuid.UUID, float], msgs: Rows, convs: Rows, name_of: dict[uuid.UUID, str],
             guests: set[uuid.UUID], since: datetime) -> list[HotCustomer]:
        score: dict[uuid.UUID, float] = defaultdict(float)
        signals: dict[uuid.UUID, list[str]] = defaultdict(list)
        last: dict[uuid.UUID, datetime] = {}

        def seen(c: uuid.UUID, t: datetime) -> None:
            if c not in last or t > last[c]:
                last[c] = t

        repeat: Counter[tuple[uuid.UUID, uuid.UUID]] = Counter()
        asks: Counter[uuid.UUID] = Counter()
        for c, unit, kind, _, at in events:
            if at < since:
                continue
            seen(c, at)
            if kind in (InteractionKind.VIEW, InteractionKind.CLICK) and unit:
                repeat[(c, unit)] += 1
            elif kind is InteractionKind.ASK_DALEEL:
                asks[c] += 1
        for (c, _), n in repeat.items():
            if n >= 3:
                score[c] += 2
                if "رجع لنفس الوحدة أكتر من مرة" not in signals[c]:
                    signals[c].append("رجع لنفس الوحدة أكتر من مرة")
        for c, n in asks.items():
            score[c] += min(n, 3) * 2
            signals[c].append(f"سأل دليل عن الوحدات {times_ar(n)}")
        fav = Counter(f[0] for f in favorites if f[2] >= since)
        for c, n in fav.items():
            score[c] += min(n, 4) * 1.5
            signals[c].append(f"حفظ {count_ar(n, UNIT_WORDS)} في المفضلة")
        for lead in upcoming:
            c = lead_customer.get(lead)
            if c:
                score[c] += 4
                signals[c].append("عنده معاينة جاية")
        for lead, months in lead_timeline.items():
            c = lead_customer.get(lead)
            if c and months <= 3:
                score[c] += 3
                signals[c].append("ناوي يشتري خلال 3 شهور")
        conv_lead: dict[uuid.UUID, uuid.UUID] = {cv[0]: cv[1] for cv in convs}
        talk: Counter[uuid.UUID] = Counter()
        for conv_id, role, at, _ in msgs:
            owner = lead_customer.get(conv_lead[conv_id]) if conv_id in conv_lead else None
            if role is MessageRole.CUSTOMER and at >= since and owner:
                talk[owner] += 1
                seen(owner, at)
        for c, n in talk.items():
            if n >= 8:
                score[c] += 1.5
                signals[c].append(f"اتكلم مع دليل كتير ({n} رسالة)")
        ranked = sorted((c for c in score if c not in guests and c in name_of), key=lambda c: -score[c])[:TOP]
        return [HotCustomer(customer_id=c, name=name_of[c], score=round(score[c], 1), signals_ar=signals[c][:4],
                            last_seen=last.get(c)) for c in ranked]

    # ============================================================ the headlines
    @staticmethod
    def _headlines(sales: SalesOut, inv: InventoryOut, cust: CustomersOut, agent: AgentOut, team: TeamOut,
                   sold_now: int, sold_prev: int, sales_now: list[Sale],
                   by_id: dict[uuid.UUID, Unit]) -> list[Headline]:
        out: list[Headline] = []
        # demand that the stock can't meet
        for d in cust.demand_types:
            if d.demand >= 3 and d.demand >= 2 * max(d.supply, 1):
                ratio = d.demand / max(d.supply, 1)
                times = "ضعف المتاح" if ratio < 2.5 else f"{ratio:.0f} أضعاف المتاح"
                out.append(Headline(tone="watch", weight=60 + min(ratio, 10) * 3, link="/units",
                                    text_ar=f"الطلب على {d.label_ar} {times}: "
                                            f"{count_ar(d.demand, CUSTOMER_WORDS)} بيدوّروا والمتاح "
                                            f"{count_ar(d.supply, UNIT_WORDS)}."))
                break
        # sales against the period before
        if sold_prev and abs(sold_now - sold_prev) / sold_prev >= 0.15:
            change = (sold_now - sold_prev) / sold_prev * 100
            out.append(Headline(tone="good" if change > 0 else "watch", weight=55 + min(abs(change), 100) / 5,
                                text_ar=f"المبيعات {'زادت' if change > 0 else 'قلّت'} {abs(change):.0f}% عن الفترة اللي "
                                        f"قبلها ({count_ar(sold_now, UNIT_WORDS)} مقابل {sold_prev})."))
        elif sold_now and not sold_prev:
            out.append(Headline(tone="good", weight=50,
                                text_ar=f"اتباع {count_ar(sold_now, UNIT_WORDS)} في الفترة دي."))
        # the fastest building
        per_building = Counter(by_id[x.unit].building.code for x in sales_now)
        if per_building:
            b, n = per_building.most_common(1)[0]
            if n >= 2:
                left = next((r.available for r in inv.buildings if r.key.endswith(f"-{b}")), 0)
                out.append(Headline(tone="good", weight=45 + n, link="/units",
                                    text_ar=f"{building_ar(b)} أسرع حاجة بتتباع: اتحجز واتباع فيها "
                                            f"{count_ar(n, UNIT_WORDS)} في الفترة، والمتاح فيها {left}."))
        # where customers drop off
        f = cust.funnel
        if f.worst_drop_pct is not None and f.worst_drop_pct >= 50:
            out.append(Headline(tone="watch", weight=40 + f.worst_drop_pct / 5,
                                text_ar=f"أكبر وقعة في رحلة العميل: من \"{f.worst_from}\" لـ \"{f.worst_to}\" "
                                        f"({f.worst_drop_pct:.0f}% مكمّلوش)."))
        att = next((s for s in f.steps if s.key == "attended"), None)
        bought = next((s for s in f.steps if s.key == "bought"), None)
        if att and bought and att.count >= 3:
            rate = bought.count / att.count * 100
            out.append(Headline(tone="good" if rate >= 30 else "info", weight=35 + rate / 5,
                                text_ar=f"{rate:.0f}% من اللي حضروا معاينة حجزوا أو اشتروا."))
        # late work and waiting customers
        if team.late_requests:
            late = "عدّى ميعاده ومحدش استلمه" if team.late_requests == 1 else "عدّوا ميعادهم ومحدش استلمهم"
            out.append(Headline(tone="watch", weight=70 + team.late_requests, link="/requests",
                                text_ar=f"{count_ar(team.late_requests, REQUEST_WORDS)} "
                                        f"{late} لسه."))
        if team.support_waiting:
            out.append(Headline(tone="watch", weight=58 + team.support_waiting, link="/support",
                                text_ar=f"{count_ar(team.support_waiting, CUSTOMER_WORDS)} "
                                        f"{'مستني' if team.support_waiting == 1 else 'مستنيين'} رد في الدعم الفني."))
        # Daleel
        if agent.reasons:
            top = agent.reasons[0]
            if top.count >= 2:
                out.append(Headline(tone="info", weight=30 + top.value / 5, link="/requests",
                                    text_ar=f"أكتر سبب تحويل للفريق: {top.label_ar} ({top.value:.0f}% من الطلبات)."))
        if agent.no_source >= 2:
            out.append(Headline(tone="watch", weight=45 + agent.no_source, link="/docs",
                                text_ar=f"دليل مالقاش إجابة في المستندات {times_ar(agent.no_source)}: المستندات "
                                        f"محتاجة تكمّل."))
        # prices and stock
        if inv.price_updating:
            out.append(Headline(tone="watch", weight=50 + inv.price_updating, link="/prices",
                                text_ar=f"{count_ar(inv.price_updating, UNIT_WORDS)} متاحة سعرها خلص ومستخبي على "
                                        f"الموقع: محتاج تجديد."))
        if inv.price_requests_pending:
            out.append(Headline(tone="info", weight=48, link="/prices",
                                text_ar=f"{count_ar(inv.price_requests_pending, PRICE_REQUEST_WORDS)} مستني موافقتك."))
        if inv.stale:
            out.append(Headline(tone="info", weight=25 + len(inv.stale), link="/offers",
                                text_ar=f"{count_ar(len(inv.stale), UNIT_WORDS)} معروضة من أكتر من {STALE_DAYS} يوم "
                                        f"ومحدش بيبص عليها: ممكن عرض."))
        if sales.months_left is not None and sales.per_month >= 1:
            out.append(Headline(tone="info", weight=28,
                                text_ar=f"بسرعة البيع الحالية ({sales.per_month:g} وحدة في الشهر) المتاح هيخلص في "
                                        f"حوالي {sales.months_left:g} شهر."))
        if cust.hot:
            h = cust.hot[0]
            out.append(Headline(tone="good", weight=42, link=f"/customers/{h.customer_id}",
                                text_ar=f"أسخن عميل دلوقتي: {h.name} ({'، '.join(h.signals_ar[:2])})."))
        out.sort(key=lambda h: -h.weight)
        return out[:6]
