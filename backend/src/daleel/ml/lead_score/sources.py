"""Where the lead score reads from the database.

    sale_price_list   the price list the simulated market sells (batch L1)
    project_shelves   each sale project's units on sale now, at their approved price (batch L2)
    histories         real leads' histories, in exactly the records the simulator writes (batch L2) — so the model is
                      shown the same kind of numbers it learned from

A lead is one customer in one project. What the customer did on the site counts for a project when it was about one
of its units (or about no unit, like the filters); talks, preferences, viewings and requests belong to the lead itself;
offers go to the customer. A purchase is a unit the team marked reserved or sold for this customer (the audit trail).
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime

from sqlalchemy import select

from daleel.db.models import (
    AuditLog,
    Booking,
    Building,
    Conversation,
    HandoffTicket,
    InteractionEvent,
    Lead,
    LeadPreference,
    Message,
    OfferRecipient,
    Phase,
    PriceList,
    Project,
    ToolCall,
    Unit,
    UnitPrice,
    ViewingSlot,
)
from daleel.db.session import Database
from daleel.domain.enums import (
    ApprovalStatus,
    Channel,
    InteractionKind,
    Market,
    MessageRole,
    PreferenceStatus,
    UnitStatus,
    UnitTypeCode,
)

from .history import ChatTurn, LeadHistory, OfferTouch, Pref, Purchase, Request, ToolUse, Touch, Viewing
from .shelf import Shelf, ShelfUnit

KINDS = (InteractionKind.VIEW, InteractionKind.CLICK, InteractionKind.DWELL, InteractionKind.FAVORITE,
         InteractionKind.UNFAVORITE, InteractionKind.SHARE, InteractionKind.ASK_DALEEL, InteractionKind.FILTER)
KNOWN = (PreferenceStatus.STATED, PreferenceStatus.INFERRED)


async def sale_price_list(db: Database) -> list[tuple[str, str, int]]:
    """Every listed unit for sale (not rentals, not land plots) with its last approved price: (code, type, EGP).
    Its status does not matter here: the simulated market starts with everything on sale."""
    async with db.session() as s:
        rows = (await s.execute(
            select(Unit.code, Unit.unit_type_code, UnitPrice.price_egp, PriceList.valid_from)
            .join(UnitPrice, UnitPrice.unit_id == Unit.id)
            .join(PriceList, PriceList.id == UnitPrice.price_list_id)
            .join(Building, Building.id == Unit.building_id)
            .join(Phase, Phase.id == Building.phase_id)
            .join(Project, Project.id == Phase.project_id)
            .where(PriceList.status == ApprovalStatus.ACTIVE, Unit.listed_at.is_not(None),
                   Project.market == Market.SALE, Unit.unit_type_code != UnitTypeCode.LAND_PLOT)
        )).all()
    latest: dict[str, tuple[str, int, date]] = {}
    for code, unit_type, price, since in rows:
        if code not in latest or since > latest[code][2]:
            latest[code] = (unit_type.value, int(price), since)
    return sorted((code, t, p) for code, (t, p, _) in latest.items())


async def project_shelves(db: Database) -> dict[uuid.UUID, Shelf]:
    """Each sale project's available units at their last approved price (what "fits the budget" means now)."""
    async with db.session() as s:
        rows = (await s.execute(
            select(Project.id, Unit.code, Unit.unit_type_code, Unit.listed_at, UnitPrice.price_egp,
                   PriceList.valid_from)
            .join(UnitPrice, UnitPrice.unit_id == Unit.id)
            .join(PriceList, PriceList.id == UnitPrice.price_list_id)
            .join(Building, Building.id == Unit.building_id)
            .join(Phase, Phase.id == Building.phase_id)
            .join(Project, Project.id == Phase.project_id)
            .where(PriceList.status == ApprovalStatus.ACTIVE, Unit.listed_at.is_not(None),
                   Unit.status == UnitStatus.AVAILABLE, Project.market == Market.SALE,
                   Unit.unit_type_code != UnitTypeCode.LAND_PLOT)
        )).all()
    latest: dict[tuple[uuid.UUID, str], tuple[str, datetime, int, date]] = {}
    for project, code, unit_type, listed, price, since in rows:
        key = (project, code)
        if listed is not None and (key not in latest or since > latest[key][3]):
            latest[key] = (unit_type.value, listed, int(price), since)
    units: dict[uuid.UUID, list[ShelfUnit]] = defaultdict(list)
    for (project, code), (t, listed, price, _) in latest.items():
        units[project].append(ShelfUnit(code, t, price, listed))
    return {p: Shelf(us) for p, us in units.items()}


async def histories(db: Database, leads: list[uuid.UUID]) -> dict[uuid.UUID, LeadHistory]:
    """The leads' whole histories (everything up to now; the features cut them at the moment they score)."""
    if not leads:
        return {}
    async with db.session() as s:
        meta = (await s.execute(select(Lead.id, Lead.customer_id, Lead.project_id, Lead.created_at)
                                .where(Lead.id.in_(leads)))).all()
        customers = {c for _, c, _, _ in meta}
        unit_rows = (await s.execute(
            select(Unit.id, Unit.code, Phase.project_id).join(Building, Building.id == Unit.building_id)
            .join(Phase, Phase.id == Building.phase_id))).all()
        unit_of = {u: (code, project) for u, code, project in unit_rows}
        events = (await s.execute(
            select(InteractionEvent.customer_id, InteractionEvent.unit_id, InteractionEvent.kind,
                   InteractionEvent.value, InteractionEvent.occurred_at)
            .where(InteractionEvent.customer_id.in_(customers), InteractionEvent.kind.in_(KINDS)))).all()
        convs = (await s.execute(select(Conversation.id, Conversation.lead_id, Conversation.channel)
                                 .where(Conversation.lead_id.in_(leads)))).all()
        conv_ids = [c for c, _, _ in convs]
        msgs = (await s.execute(select(Message.conversation_id, Message.created_at)
                                .where(Message.conversation_id.in_(conv_ids),
                                       Message.role == MessageRole.CUSTOMER))).all() if conv_ids else []
        tools = (await s.execute(select(Message.conversation_id, ToolCall.tool, Message.created_at)
                                 .join(Message, Message.id == ToolCall.message_id)
                                 .where(Message.conversation_id.in_(conv_ids)))).all() if conv_ids else []
        prefs = (await s.execute(select(LeadPreference.lead_id, LeadPreference.field, LeadPreference.value,
                                        LeadPreference.updated_at)
                                 .where(LeadPreference.lead_id.in_(leads), LeadPreference.status.in_(KNOWN),
                                        LeadPreference.value.is_not(None)))).all()
        bookings = (await s.execute(
            select(Booking.lead_id, Booking.created_at, ViewingSlot.starts_at, Booking.status, Booking.marked_at,
                   Booking.cancelled_at, Booking.unit_id)
            .join(ViewingSlot, ViewingSlot.id == Booking.slot_id).where(Booking.lead_id.in_(leads)))).all()
        tickets = (await s.execute(select(HandoffTicket.lead_id, HandoffTicket.created_at, HandoffTicket.reason,
                                          HandoffTicket.claimed_at)
                                   .where(HandoffTicket.lead_id.in_(leads)))).all()
        offers = (await s.execute(select(OfferRecipient.customer_id, OfferRecipient.sent_at, OfferRecipient.clicked_at)
                                  .where(OfferRecipient.customer_id.in_(customers),
                                         OfferRecipient.sent_at.is_not(None)))).all()
        sales = (await s.execute(select(AuditLog.entity_id, AuditLog.after, AuditLog.occurred_at)
                                 .where(AuditLog.action == "unit.status"))).all()

    out: dict[uuid.UUID, LeadHistory] = {}
    by_customer: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    project_of: dict[uuid.UUID, uuid.UUID] = {}
    for lead, customer, project, created in meta:
        out[lead] = LeadHistory(lead=str(lead), signed_up_at=created)
        by_customer[customer].append(lead)
        project_of[lead] = project
    for customer, event_unit, kind, amount, at in events:
        place = unit_of.get(event_unit) if event_unit else None      # (code, project), or None: no unit (filters)
        code = place[0] if place else None
        for lead in by_customer.get(customer, []):
            if place is None or place[1] == project_of[lead]:
                out[lead].touches.append(Touch(at, kind, code, float(amount) if amount is not None else None))
    conv_lead = {c: (lead, channel) for c, lead, channel in convs}
    for conv, at in msgs:
        lead, channel = conv_lead[conv]
        out[lead].chats.append(ChatTurn(at, str(conv), voice=channel is Channel.VOICE))
    for conv, tool, at in tools:
        out[conv_lead[conv][0]].tools.append(ToolUse(at, tool))
    for lead, field, said, at in prefs:
        if said is not None:
            out[lead].prefs.append(Pref(at, field, said))
    for lead, booked, slot, status, marked, cancelled, booked_unit in bookings:
        code = unit_of.get(booked_unit, (None, None))[0] if booked_unit else None
        out[lead].viewings.append(Viewing(booked, slot, status, marked, cancelled, code))
    for lead, at, reason, claimed in tickets:
        out[lead].requests.append(Request(at, reason, claimed))
    for customer, sent, clicked in offers:
        if sent is None:
            continue
        for lead in by_customer.get(customer, []):
            out[lead].offers.append(OfferTouch(sent, clicked))
    for entity, after, at in sales:
        after = after or {}
        if after.get("status") not in ("sold", "reserved") or not after.get("customer"):
            continue
        try:
            customer = uuid.UUID(str(after["customer"]))
            code, project = unit_of[uuid.UUID(entity)]
        except (ValueError, KeyError):
            continue
        for lead in by_customer.get(customer, []):
            if project_of[lead] == project:
                out[lead].purchases.append(Purchase(at, code, sold=after["status"] == "sold"))
    return {k: v.sort() for k, v in out.items()}
