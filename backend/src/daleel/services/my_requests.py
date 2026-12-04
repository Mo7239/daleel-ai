"""The customer's requests to the sales team ("طلباتي"): the tickets Daleel opened for them (a call, a discount
question, a complaint...), what is happening with each, and withdrawing one nobody has picked up yet.

The ticket's summary is NOT shown: it was written for the sales rep. The customer sees the reason, the status and
by when someone will contact them, and — once a rep closed it — the rep's reply. Cancelling goes through
CrmService.cancel_ticket (the same rule as the chat).
"""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import select

from daleel.core.clock import Clock
from daleel.db.models import HandoffTicket, Lead
from daleel.db.session import Database
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import ActorType, HandoffReason, TicketStatus
from daleel.services.crm import CrmService

SHOWN = 30

REASON_AR = {
    HandoffReason.HOT_LEAD: "متابعة من فريق المبيعات",
    HandoffReason.HUMAN_REQUESTED: "طلبت تكلم حد من المبيعات",
    HandoffReason.COMPLAINT: "شكوى",
    HandoffReason.DISCOUNT_REQUEST: "طلب خصم",
    HandoffReason.LEGAL_QUESTION: "سؤال قانوني",
    HandoffReason.PRICE_CONFLICT: "استفسار عن السعر",
    HandoffReason.NO_SOURCE: "سؤال محتاج حد من الفريق",
    HandoffReason.DATA_DELETION: "طلب مسح بياناتك",
}
STATUS_AR = {
    TicketStatus.OPEN: "مستني حد يستلمه",
    TicketStatus.ASSIGNED: "مع موظف المبيعات",
    TicketStatus.RESOLVED: "اتقفل",
    TicketStatus.CANCELLED: "اتلغى",
}


class RequestCard(BaseModel):
    """Output: one request on the requests page."""
    code: str                            # "T-7F3K9Q"
    reason: HandoffReason
    reason_ar: str
    status: TicketStatus
    status_ar: str
    created_at: datetime                 # Cairo local
    created_ar: str
    due_ar: str | None                   # "هيكلمك حد قبل السبت 5 ديسمبر الساعة 1 الضهر" (open / assigned only)
    can_cancel: bool                     # only before a rep picked it up
    reply_ar: str | None = None          # the sales team's answer (closed with a reply)
    replied_ar: str | None = None        # when: "الخميس 26 نوفمبر الساعة 3 العصر"


class MyRequestsOut(BaseModel):
    """Output: GET /me/requests — newest first."""
    requests: list[RequestCard]


class CancelRequestOut(BaseModel):
    message_ar: str


class MyRequests:
    def __init__(self, db: Database, clock: Clock, crm: CrmService) -> None:
        self._db = db
        self._clock = clock
        self._crm = crm

    async def page(self, customer_id: uuid.UUID) -> MyRequestsOut:
        stmt = (select(HandoffTicket).join(Lead, HandoffTicket.lead_id == Lead.id)
                .where(Lead.customer_id == customer_id)
                .order_by(HandoffTicket.created_at.desc(), HandoffTicket.code).limit(SHOWN))
        async with self._db.session() as s:
            tickets = (await s.scalars(stmt)).all()
        return MyRequestsOut(requests=[self._card(t) for t in tickets])

    def _card(self, t: HandoffTicket) -> RequestCard:
        tz = self._clock.tz
        created = t.created_at.astimezone(tz)
        live = t.status in (TicketStatus.OPEN, TicketStatus.ASSIGNED)
        who = "القسم المختص" if t.reason is HandoffReason.DATA_DELETION else "حد من فريق المبيعات"
        due = f"هيتواصل معاك {who} قبل {when_label(t.sla_due_at.astimezone(tz))}" if live else None
        return RequestCard(code=t.code, reason=t.reason, reason_ar=REASON_AR[t.reason], status=t.status,
                           status_ar=STATUS_AR[t.status], created_at=created, created_ar=when_label(created),
                           due_ar=due, can_cancel=t.status is TicketStatus.OPEN, reply_ar=t.reply_ar,
                           replied_ar=when_label(t.resolved_at.astimezone(tz)) if t.reply_ar and t.resolved_at
                           else None)

    async def cancel(self, customer_id: uuid.UUID, code: str) -> CancelRequestOut:
        """NotFound for someone else's code; Conflict when a rep already picked it up (or it is closed)."""
        view = await self._crm.cancel_ticket(customer_id, code, actor=ActorType.CUSTOMER)
        return CancelRequestOut(message_ar=f"تمام، لغينا الطلب {view.code}، ومحدش هيكلمك بخصوصه.")
