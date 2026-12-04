"""What the team reads about a customer — shared by "الطلبات" (request_desk) and "العملاء" (customers_desk): what
they want (in words), the units they saved or turned down, their viewings, their conversation with Daleel, and the
Arabic names of stages, reasons and statuses. Reads only; every function takes the caller's session.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.db.models import Booking, Conversation, LeadPreference, LeadUnit, Message, Unit, UnitType, ViewingSlot
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import (
    BookingStatus,
    FeedbackReason,
    Governorate,
    LeadStage,
    MessageRole,
    PreferenceField,
    UnitFeedback,
)
from daleel.domain.places import GOVERNORATE_AR

MESSAGES_SHOWN = 150

STAGE_AR = {
    LeadStage.NEW: "جديد", LeadStage.CONTACTED: "اتكلمنا معاه", LeadStage.QUALIFIED: "عارف هو عاوز إيه",
    LeadStage.RECOMMENDED: "اترشحله وحدات", LeadStage.VIEWING_BOOKED: "حاجز معاينة",
    LeadStage.NEGOTIATION: "تفاوض", LeadStage.WON: "اشترى", LeadStage.LOST: "مش مهتم",
}
FEEDBACK_AR = {
    FeedbackReason.PRICE: "السعر", FeedbackReason.AREA: "المساحة", FeedbackReason.VIEW: "الفيو",
    FeedbackReason.FLOOR: "الدور", FeedbackReason.DELIVERY: "التسليم", FeedbackReason.FINISHING: "التشطيب",
    FeedbackReason.LOCATION: "المكان", FeedbackReason.OTHER: "سبب تاني", FeedbackReason.NONE: "من غير سبب",
}
VIEWING_AR = {
    BookingStatus.BOOKED: "محجوزة", BookingStatus.COMPLETED: "حضر", BookingStatus.NO_SHOW: "محضرش",
    BookingStatus.CANCELLED: "اتلغت", BookingStatus.RESCHEDULED: "اتغير ميعادها",
}


class RejectedUnit(BaseModel):
    code: str
    reason_ar: str


class ViewingLine(BaseModel):
    code: str
    unit_code: str | None
    when_ar: str
    status_ar: str


class ChatLine(BaseModel):
    role: Literal["customer", "assistant", "staff"]
    text: str
    at: datetime
    voice: bool = False                            # the customer said it in the voice screen ("صوت")


async def wants(s: AsyncSession, lead_id: uuid.UUID) -> list[str]:
    prefs = (await s.scalars(select(LeadPreference).where(LeadPreference.lead_id == lead_id))).all()
    types = dict((await s.execute(select(UnitType.code, UnitType.name_ar))).all())
    out = []
    for p in sorted(prefs, key=lambda p: list(PreferenceField).index(p.field)):
        text = preference_ar(p.field, p.value or "", {str(k): v for k, v in types.items()})
        if text:
            out.append(text)
    return out

async def units(s: AsyncSession, lead_id: uuid.UUID) -> tuple[list[str], list[RejectedUnit]]:
    rows = (await s.execute(select(Unit.code, LeadUnit.feedback, LeadUnit.reason)
                            .select_from(LeadUnit).join(Unit, LeadUnit.unit_id == Unit.id)
                            .where(LeadUnit.lead_id == lead_id,
                                   LeadUnit.feedback.in_([UnitFeedback.LIKED, UnitFeedback.REJECTED]))
                            .order_by(LeadUnit.updated_at.desc()))).all()
    liked = [c for c, fb, _ in rows if fb is UnitFeedback.LIKED]
    rejected = [RejectedUnit(code=c, reason_ar=FEEDBACK_AR.get(r, "سبب تاني") if r else "من غير سبب")
                for c, fb, r in rows if fb is UnitFeedback.REJECTED]
    return liked, rejected

async def viewings(s: AsyncSession, lead_id: uuid.UUID, tz: ZoneInfo) -> list[ViewingLine]:
    rows = (await s.execute(select(Booking.code, Unit.code, ViewingSlot.starts_at, Booking.status)
                            .select_from(Booking).join(ViewingSlot, Booking.slot_id == ViewingSlot.id)
                            .outerjoin(Unit, Booking.unit_id == Unit.id)
                            .where(Booking.lead_id == lead_id, Booking.status != BookingStatus.RESCHEDULED)
                            .order_by(ViewingSlot.starts_at.desc()).limit(10))).all()
    return [ViewingLine(code=b, unit_code=u, when_ar=when_label(at.astimezone(tz)), status_ar=VIEWING_AR[st])
            for b, u, at, st in rows]

async def conversation(s: AsyncSession, lead_id: uuid.UUID) -> list[ChatLine]:
    """The customer's messages and Daleel's replies (their chats with this project, oldest first)."""
    roles: dict[MessageRole, Literal["customer", "assistant", "staff"]] = {
        MessageRole.CUSTOMER: "customer", MessageRole.ASSISTANT: "assistant", MessageRole.STAFF: "staff"}
    rows = (await s.execute(select(Message.role, Message.content, Message.created_at, Message.display)
                            .join(Conversation, Message.conversation_id == Conversation.id)
                            .where(Conversation.lead_id == lead_id, Message.role.in_(list(roles)))
                            .order_by(Message.created_at.desc(), Message.id.desc())
                            .limit(MESSAGES_SHOWN))).all()
    return [ChatLine(role=roles[r], text=c, at=at,
                     voice=r is MessageRole.CUSTOMER and isinstance(d, dict) and d.get("voice") is True)
            for r, c, at, d in reversed(rows)]


# ------------------------------------------------------------------------------------------------ preferences
_PREF_AR = {
    PreferenceField.BUDGET_TOTAL: "الميزانية", PreferenceField.DOWN_PAYMENT_MAX: "أقصى مقدم",
    PreferenceField.INSTALLMENT_QUARTERLY_MAX: "أقصى قسط كل 3 شهور", PreferenceField.UNIT_TYPE: "النوع",
    PreferenceField.DELIVERY_BY: "يستلم قبل", PreferenceField.PHASE: "المرحلة", PreferenceField.VIEW: "الفيو",
    PreferenceField.FLOOR_PREF: "الدور", PreferenceField.PURPOSE: "الغرض", PreferenceField.AREA_MIN: "أقل مساحة",
    PreferenceField.PURCHASE_TIMELINE: "هيشتري خلال", PreferenceField.GOVERNORATE: "المحافظة",
}
_MONEY = {PreferenceField.BUDGET_TOTAL, PreferenceField.DOWN_PAYMENT_MAX, PreferenceField.INSTALLMENT_QUARTERLY_MAX}
_VALUES_AR = {
    "garden": "جنينة", "pool": "حمام سباحة", "street": "شارع", "landscape": "لاندسكيب",
    "ground": "أرضي", "low": "دور قريب", "middle": "دور متوسط", "high": "دور عالي",
    "living": "سكن", "investment": "استثمار", "dont_care": "مش فارقة",
}


def preference_ar(field: PreferenceField, value: str, types: dict[str, str]) -> str | None:
    """One preference as the rep reads it: "الميزانية: 5.5 مليون", "جاهزة للاستلام". None = nothing to show."""
    if field is PreferenceField.READY_NOW:
        return "عاوزها جاهزة للاستلام" if value == "true" else None
    if field is PreferenceField.GARDEN_REQUIRED:
        return "لازم جنينة" if value == "true" else None
    if field is PreferenceField.PROJECT:
        return None
    label = _PREF_AR.get(field)
    if label is None:
        return None
    if field in _MONEY and value.isdigit():
        n = int(value)
        shown = f"{n / 1_000_000:.2f}".rstrip("0").rstrip(".") + " مليون" if n >= 1_000_000 else f"{n:,} جنيه"
    elif field is PreferenceField.UNIT_TYPE:
        shown = types.get(value, value)
    elif field is PreferenceField.AREA_MIN:
        shown = f"{value} م²"
    elif field is PreferenceField.PURCHASE_TIMELINE:
        shown = f"{value} شهر"
    elif field is PreferenceField.GOVERNORATE and value in Governorate:
        shown = GOVERNORATE_AR[Governorate(value)]
    else:
        shown = _VALUES_AR.get(value, value)
    return f"{label}: {shown}"
