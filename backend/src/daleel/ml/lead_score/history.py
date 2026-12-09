"""What the system knows about one lead, as plain records (batch L1).

The same shape whether it was read from the database (a real lead, batch L2) or written by the simulator (a synthetic
one): the features are computed from this and nothing else, so what the model learned on is exactly what it is shown
later. Every record carries the moment it happened; `until(t)` keeps only what was known at t — a snapshot can never
see its own future.

    touches     the site: a unit seen or opened, time on it, the heart, a share, "اسأل دليل", the filters
    chats       the customer's own messages to Daleel (and whether by voice)
    tools       what Daleel looked up for the customer (a price, the payment plans …)
    prefs       what the customer told Daleel: budget, type, timeline (months), purpose …
    viewings    booked viewings and what became of them
    requests    the customer's requests to the team (handoffs), and when the team took them
    offers      offers sent to the customer, and whether they opened them
    purchases   units the team marked reserved or sold for this customer — what the model learns to foresee
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime

from daleel.domain.enums import BookingStatus, HandoffReason, InteractionKind, PreferenceField


@dataclass(frozen=True, slots=True)
class Touch:
    at: datetime
    kind: InteractionKind
    unit: str | None = None
    value: float | None = None              # dwell: seconds on the unit's page


@dataclass(frozen=True, slots=True)
class ChatTurn:
    at: datetime
    conversation: str
    voice: bool = False


@dataclass(frozen=True, slots=True)
class ToolUse:
    at: datetime
    tool: str                               # the MCP tool's name: "get_payment_plans", "get_unit_price" …


@dataclass(frozen=True, slots=True)
class Pref:
    at: datetime
    field: PreferenceField
    value: str                              # normalized, as LeadPreference keeps it ("9500000", "3", "investment")


@dataclass(frozen=True, slots=True)
class Viewing:
    booked_at: datetime
    slot_at: datetime
    status: BookingStatus
    marked_at: datetime | None = None       # attended / no-show recorded
    cancelled_at: datetime | None = None
    unit: str | None = None

    def known_status(self, t: datetime) -> BookingStatus:
        """What the system knew about it at t: booked until it was cancelled or marked."""
        if self.cancelled_at is not None and self.cancelled_at <= t:
            return BookingStatus.CANCELLED
        if self.marked_at is not None and self.marked_at <= t and self.status in (BookingStatus.COMPLETED,
                                                                                  BookingStatus.NO_SHOW):
            return self.status
        return BookingStatus.BOOKED


@dataclass(frozen=True, slots=True)
class Request:
    at: datetime
    reason: HandoffReason
    claimed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class OfferTouch:
    sent_at: datetime
    clicked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Purchase:
    at: datetime
    unit: str
    sold: bool                              # sold, or reserved


@dataclass(slots=True)
class LeadHistory:
    lead: str
    signed_up_at: datetime
    touches: list[Touch] = field(default_factory=list)
    chats: list[ChatTurn] = field(default_factory=list)
    tools: list[ToolUse] = field(default_factory=list)
    prefs: list[Pref] = field(default_factory=list)
    viewings: list[Viewing] = field(default_factory=list)
    requests: list[Request] = field(default_factory=list)
    offers: list[OfferTouch] = field(default_factory=list)
    purchases: list[Purchase] = field(default_factory=list)

    def sort(self) -> LeadHistory:
        """Every list in time order (the features look things up by time)."""
        self.touches.sort(key=lambda r: r.at)
        self.chats.sort(key=lambda r: r.at)
        self.tools.sort(key=lambda r: r.at)
        self.prefs.sort(key=lambda r: r.at)
        self.viewings.sort(key=lambda r: r.booked_at)
        self.requests.sort(key=lambda r: r.at)
        self.offers.sort(key=lambda r: r.sent_at)
        self.purchases.sort(key=lambda r: r.at)
        return self

    def until(self, t: datetime) -> LeadHistory:
        """Only what was known at t (a viewing keeps what was known of it then: see Viewing.known_status)."""
        return replace(
            self,
            touches=[r for r in self.touches if r.at <= t],
            chats=[r for r in self.chats if r.at <= t],
            tools=[r for r in self.tools if r.at <= t],
            prefs=[r for r in self.prefs if r.at <= t],
            viewings=[r for r in self.viewings if r.booked_at <= t],
            requests=[replace(r, claimed_at=r.claimed_at if r.claimed_at and r.claimed_at <= t else None)
                      for r in self.requests if r.at <= t],
            offers=[replace(r, clicked_at=r.clicked_at if r.clicked_at and r.clicked_at <= t else None)
                    for r in self.offers if r.sent_at <= t],
            purchases=[r for r in self.purchases if r.at <= t],
        )

    def first_purchase(self) -> datetime | None:
        return min((p.at for p in self.purchases), default=None)
