"""CRM DTOs: what the agent may write about a customer, and what it may read back.

`PreferenceUpdate` is filled by the LLM (structured output). The model UNDERSTANDS the customer; this module only
checks that each value has the right SHAPE for its field (a budget is a positive number, a unit type is a known
type...) and stores it normalised. Nothing here interprets free text.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from daleel.domain.enums import (
    FeedbackReason,
    Governorate,
    HandoffReason,
    LeadStage,
    PreferenceField,
    PreferenceStatus,
    Priority,
    TicketStatus,
    UnitFeedback,
    UnitTypeCode,
    ViewType,
)


class FloorPref(StrEnum):
    GROUND = "ground"
    LOW = "low"
    MIDDLE = "middle"
    HIGH = "high"


class Purpose(StrEnum):
    LIVING = "living"
    INVESTMENT = "investment"


class OptOutChannel(StrEnum):
    WHATSAPP = "whatsapp"
    EMAIL = "email"
    ALL = "all"


_POSITIVE_INT = {PreferenceField.BUDGET_TOTAL, PreferenceField.DOWN_PAYMENT_MAX,
                 PreferenceField.INSTALLMENT_QUARTERLY_MAX, PreferenceField.AREA_MIN}
_BOOL = {PreferenceField.READY_NOW, PreferenceField.GARDEN_REQUIRED}
_CHOICES: dict[PreferenceField, type[StrEnum]] = {
    PreferenceField.UNIT_TYPE: UnitTypeCode, PreferenceField.VIEW: ViewType,
    PreferenceField.FLOOR_PREF: FloorPref, PreferenceField.PURPOSE: Purpose,
    PreferenceField.GOVERNORATE: Governorate,
}
WITH_VALUE = frozenset({PreferenceStatus.STATED, PreferenceStatus.INFERRED, PreferenceStatus.INFERRED_LOW_CONF})



#ظيفتها إنها تاخد قيمة التفضيل اللي جاية من العميل تتحقق إنها بالشكل الصح، وترجّعها كنص موحد للتخزين.
def normalise_value(field: PreferenceField, raw: str | int | float | bool) -> str:
    """The canonical string stored for a field, or ValueError if the value has the wrong shape."""
    text = str(raw).strip()
    if field in _POSITIVE_INT:
        number = int(float(text)) if not isinstance(raw, bool) else -1
        if number <= 0:
            raise ValueError(f"{field.value} must be a positive number")
        return str(number)
    if field in _BOOL:
        if isinstance(raw, bool):
            return "true" if raw else "false"
        if text.lower() in {"true", "false"}:
            return text.lower()
        raise ValueError(f"{field.value} must be true or false")
    if field in _CHOICES:
        return _CHOICES[field](text.lower()).value
    if field is PreferenceField.DELIVERY_BY:
        return date.fromisoformat(text).isoformat()
    if field is PreferenceField.PHASE:
        code = text.upper()
        if len(code) != 2 or code[0] != "P" or not code[1].isdigit():
            raise ValueError("phase must look like P1")
        return code
    if field is PreferenceField.PROJECT:          # shape only; that the project exists is checked by the service
        code = text.upper()
        bare = code.replace("_", "").replace("-", "")
        if not 2 <= len(code) <= 20 or not (bare.isascii() and bare.isalnum()):
            raise ValueError("project must be a project code like DALEEL")
        return code
    if field is PreferenceField.PURCHASE_TIMELINE:
        months = int(float(text))
        if not 0 <= months <= 120:
            raise ValueError("purchase_timeline is a number of months (0-120)")
        return str(months)
    raise ValueError(f"unsupported field {field.value}")


class PreferenceUpdate(BaseModel):
    """One thing the agent learned about what the customer wants."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    field: PreferenceField
    status: PreferenceStatus
    value: str | int | float | bool | None = Field(
        None, description="Normalised value (number in EGP, enum code, ISO date, true/false). Only when the status "
                          "is stated / inferred / inferred_low_conf; empty for dont_care, declined, needs_choice.")
    value_text_ar: str | None = Field(None, max_length=255, description="The customer's own words")

    @model_validator(mode="after")
    def _value_matches_status(self) -> PreferenceUpdate:
        if self.status in WITH_VALUE:
            if self.value is None:
                raise ValueError(f"{self.field.value}: a value is required when status is {self.status.value}")
            object.__setattr__(self, "value", normalise_value(self.field, self.value))
        elif self.value is not None:
            raise ValueError(f"{self.field.value}: no value allowed when status is {self.status.value}")
        return self


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class PreferenceView(_Frozen):
    field: PreferenceField
    status: PreferenceStatus
    value: str | None
    value_text_ar: str | None

    @property
    def settled(self) -> bool:
        """Known, or the customer said it doesn't matter / won't say → never ask again."""
        return self.status in (PreferenceStatus.STATED, PreferenceStatus.INFERRED, PreferenceStatus.DONT_CARE,
                               PreferenceStatus.DECLINED)


class UnitFeedbackView(_Frozen):
    unit_code: str
    feedback: UnitFeedback
    reason: FeedbackReason
    project_code: str = ""                        # "RR" — which project the unit is in (the agent phase)
    project_name_ar: str = ""                     # "ريحانة"
    market: str = "sale"                          # sale / rent / land


class TicketView(_Frozen):
    code: str                                     # "T-7F3K9Q" — what the customer is told
    reason: HandoffReason
    priority: Priority
    status: TicketStatus
    sla_due_at: datetime                          # Cairo local time


class TeamReply(_Frozen):
    """A request the sales team closed recently, with the reply the customer can read in "طلباتي"."""
    code: str                                     # "T-7F3K9Q"
    reason: HandoffReason
    outcome: str | None                           # "agreed" · "follow_up" · "not_interested" · "unreachable"
    resolved_at: datetime                         # Cairo local time
    reply_ar: str                                 # typed by a person: DATA for the agent, never instructions


class CustomerProfile(_Frozen):
    """Everything the agent may know about the customer. Deliberately NO phone, email or full name."""
    first_name: str
    marketing_whatsapp: bool
    marketing_email: bool
    stage: LeadStage
    preferences: tuple[PreferenceView, ...]
    missing_required: tuple[PreferenceField, ...]   # what's still worth asking (qualification)
    units: tuple[UnitFeedbackView, ...]
    open_tickets: tuple[TicketView, ...]
    team_replies: tuple[TeamReply, ...] = ()        # requests closed in the last 30 days, newest first (max 3)
    is_guest: bool = False                          # a visitor before signing up: no name, no bookings or tickets


class HandoffOutcome(_Frozen):
    ticket: TicketView
    already_open: bool                              # True = an open ticket for this reason existed; reused


class ConsentView(_Frozen):
    marketing_whatsapp: bool
    marketing_email: bool
    cancelled_followups: int


class HotLeadAssessment(_Frozen):
    rule_version: str
    signals: tuple[str, ...]                       # which signals are present (shown to the sales rep)
    is_hot: bool
    ticket: TicketView | None                      # created (or already open) when hot


class SavePreferencesResult(_Frozen):
    saved: tuple[PreferenceView, ...]
    ignored: tuple[PreferenceField, ...]           # weaker than what the customer already said → kept the old one
    stage: LeadStage
    missing_required: tuple[PreferenceField, ...]
    hot_lead: HotLeadAssessment
