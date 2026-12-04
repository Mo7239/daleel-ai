"""CrmService on the seeded data: profile privacy, preference rules, stages, handoffs, consent and hot leads."""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select, update

from daleel.core.clock import FixedClock
from daleel.core.config import BookingSettings, CrmSettings
from daleel.core.errors import NotFound
from daleel.db.models import (
    Activity,
    Conversation,
    Customer,
    FollowupJob,
    HandoffTicket,
    Lead,
    Message,
    Project,
    ToolCall,
)
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.crm import OptOutChannel, PreferenceUpdate
from daleel.domain.enums import (
    ActivityKind,
    ActorType,
    Channel,
    FeedbackReason,
    FollowupStatus,
    HandoffReason,
    LeadStage,
    MessageRole,
    PreferenceField,
    PreferenceStatus,
    Priority,
    TicketOutcome,
    TicketStatus,
    UnitFeedback,
)
from daleel.services.booking import BookingService
from daleel.services.crm import CrmService
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.leads import ProjectDirectory
from daleel.services.slots import SlotPlanner
from daleel.services.tickets import TicketDesk

CAIRO = ZoneInfo("Africa/Cairo")
NOW = datetime(2026, 10, 12, 8, 0, tzinfo=CAIRO)
F, S = PreferenceField, PreferenceStatus
PHONE, EMAIL = "+201099988877", "karim@example.com"


@dataclass
class World:
    db: Database
    crm: CrmService
    hot: HotLeadEvaluator
    customer: uuid.UUID


def _pref(field: PreferenceField, status: PreferenceStatus, value: str | int | bool | None = None) -> PreferenceUpdate:
    return PreferenceUpdate(field=field, status=status, value=value)


@pytest.fixture
async def world(seeded_db: Database) -> AsyncIterator[World]:
    clock = FixedClock(NOW, CAIRO)
    desk = TicketDesk(clock, CrmSettings())
    hot = HotLeadEvaluator(seeded_db, clock, CrmSettings(), desk)
    crm = CrmService(seeded_db, clock, ProjectDirectory(seeded_db, "DALEEL"), desk, hot)
    async with UnitOfWork(seeded_db) as uow:
        c = Customer(full_name="كريم سامي عبد الله", first_name="كريم", phone_e164=PHONE, email=EMAIL,
                     password_hash="x", marketing_whatsapp=True, marketing_email=True)   # opted in at signup
        uow.session.add(c)
        await uow.commit()
    yield World(seeded_db, crm, hot, c.id)


async def _lead(w: World) -> Lead:
    async with w.db.session() as s:
        lead = await s.scalar(select(Lead).where(Lead.customer_id == w.customer))
    assert lead is not None
    return lead


# ---------------------------------------------------------------- profile
async def test_profile_exposes_first_name_only(world: World) -> None:
    p = await world.crm.profile(world.customer)
    assert p.first_name == "كريم" and p.stage is LeadStage.NEW
    dumped = p.model_dump_json()
    assert PHONE not in dumped and EMAIL not in dumped and "عبد الله" not in dumped
    assert p.missing_required == (F.BUDGET_TOTAL, F.UNIT_TYPE, F.READY_NOW)


# ---------------------------------------------------------------- preferences + stages
async def test_required_preferences_qualify_the_lead(world: World) -> None:
    r = await world.crm.save_preferences(world.customer, [
        _pref(F.BUDGET_TOTAL, S.STATED, 9_000_000), _pref(F.UNIT_TYPE, S.STATED, "apartment_3br"),
        _pref(F.READY_NOW, S.DONT_CARE)], actor=ActorType.AGENT)
    assert r.stage is LeadStage.QUALIFIED and r.missing_required == ()
    async with world.db.session() as s:
        kinds = list(await s.scalars(select(Activity.kind)))
    assert kinds.count(ActivityKind.PREFERENCE_CHANGE) == 3 and kinds.count(ActivityKind.STAGE_CHANGE) == 2


async def test_a_guess_never_overwrites_what_the_customer_said(world: World) -> None:
    await world.crm.save_preferences(world.customer, [_pref(F.BUDGET_TOTAL, S.STATED, 9_000_000)],
                                     actor=ActorType.AGENT)
    r = await world.crm.save_preferences(world.customer, [_pref(F.BUDGET_TOTAL, S.INFERRED_LOW_CONF, 6_000_000)],
                                         actor=ActorType.AGENT)
    assert r.ignored == (F.BUDGET_TOTAL,)
    prefs = {p.field: p for p in (await world.crm.profile(world.customer)).preferences}
    assert prefs[F.BUDGET_TOTAL].value == "9000000"
    r = await world.crm.save_preferences(world.customer, [_pref(F.BUDGET_TOTAL, S.STATED, 8_000_000)],
                                         actor=ActorType.AGENT)                    # the customer changed their mind
    assert r.ignored == () and r.saved[0].value == "8000000"


async def test_stage_never_moves_backwards(world: World) -> None:
    await world.crm.profile(world.customer)                                         # creates the lead
    async with UnitOfWork(world.db) as uow:
        await uow.session.execute(update(Lead).values(stage=LeadStage.NEGOTIATION))
        await uow.commit()
    r = await world.crm.save_preferences(world.customer, [
        _pref(F.BUDGET_TOTAL, S.STATED, 9_000_000), _pref(F.UNIT_TYPE, S.STATED, "duplex"),
        _pref(F.READY_NOW, S.STATED, True)], actor=ActorType.AGENT)
    assert r.stage is LeadStage.NEGOTIATION


# ---------------------------------------------------------------- unit feedback
async def test_rejection_is_kept_and_shown_does_not_erase_it(world: World) -> None:
    await world.crm.record_unit_feedback(world.customer, "A-019", UnitFeedback.REJECTED, FeedbackReason.PRICE,
                                         actor=ActorType.AGENT)
    again = await world.crm.record_unit_feedback(world.customer, "a-019", UnitFeedback.SHOWN, FeedbackReason.NONE,
                                                 actor=ActorType.AGENT)
    assert (again.feedback, again.reason) == (UnitFeedback.REJECTED, FeedbackReason.PRICE)
    assert (await _lead(world)).stage is LeadStage.RECOMMENDED
    with pytest.raises(NotFound):
        await world.crm.record_unit_feedback(world.customer, "Z-999", UnitFeedback.SHOWN, FeedbackReason.NONE,
                                             actor=ActorType.AGENT)


# ---------------------------------------------------------------- handoffs
@pytest.mark.parametrize(("reason", "priority", "due"), [            # NOW: Monday 08:00, the center opens at 10:00
    (HandoffReason.COMPLAINT, Priority.HIGH, datetime(2026, 10, 12, 12, 0, tzinfo=CAIRO)),          # 2 working h
    (HandoffReason.HUMAN_REQUESTED, Priority.NORMAL, datetime(2026, 10, 12, 14, 0, tzinfo=CAIRO)),  # 4 working h
    (HandoffReason.LEGAL_QUESTION, Priority.NORMAL, datetime(2026, 10, 14, 18, 0, tzinfo=CAIRO)),   # 3 days × 8 h
])
async def test_ticket_priority_and_sla(world: World, reason: HandoffReason, priority: Priority, due: datetime) -> None:
    out = await world.crm.request_handoff(world.customer, reason, "العميل عاوز يكلم حد", key=f"k:{reason}",
                                          actor=ActorType.AGENT)
    assert out.ticket.code.startswith("T-") and out.ticket.priority is priority
    assert out.ticket.sla_due_at == due                                    # working hours of the sales center


async def test_one_open_ticket_per_reason(world: World) -> None:
    first = await world.crm.request_handoff(world.customer, HandoffReason.DISCOUNT_REQUEST, "طالب خصم على A-019",
                                            key="conv1:discount", actor=ActorType.AGENT)
    again = await world.crm.request_handoff(world.customer, HandoffReason.DISCOUNT_REQUEST, "طالب خصم تاني",
                                            key="conv2:discount", actor=ActorType.AGENT)
    other = await world.crm.request_handoff(world.customer, HandoffReason.COMPLAINT, "شكوى من التأخير",
                                            key="conv2:complaint", actor=ActorType.AGENT)
    assert again.already_open and again.ticket.code == first.ticket.code
    assert not other.already_open and other.ticket.code != first.ticket.code
    assert len((await world.crm.profile(world.customer)).open_tickets) == 2


async def test_the_agent_knows_the_teams_recent_replies(world: World) -> None:
    """A request the team closed with a reply shows up in the profile (newest first, last 30 days only)."""
    recent = await world.crm.request_handoff(world.customer, HandoffReason.DISCOUNT_REQUEST, "طالب خصم",
                                             key="conv1:discount", actor=ActorType.AGENT)
    old = await world.crm.request_handoff(world.customer, HandoffReason.COMPLAINT, "شكوى",
                                          key="conv1:complaint", actor=ActorType.AGENT)
    utc = NOW.astimezone(ZoneInfo("UTC"))
    async with world.db.session() as s:
        for code, when, reply in ((recent.ticket.code, utc - timedelta(days=2), "اتوافق على خصم الكاش"),
                                  (old.ticket.code, utc - timedelta(days=40), "اتحلت")):
            await s.execute(update(HandoffTicket).where(HandoffTicket.code == code).values(
                status=TicketStatus.RESOLVED, outcome=TicketOutcome.AGREED, resolved_at=when, reply_ar=reply))
        await s.commit()
    profile = await world.crm.profile(world.customer)
    assert [(r.code, r.outcome, r.reply_ar) for r in profile.team_replies] == [
        (recent.ticket.code, "agreed", "اتوافق على خصم الكاش")]
    assert profile.open_tickets == ()


# ---------------------------------------------------------------- consent
async def test_opt_out_stops_scheduled_followups_on_that_channel_only(world: World) -> None:
    await world.crm.profile(world.customer)
    lead = await _lead(world)
    async with UnitOfWork(world.db) as uow:
        uow.session.add_all([
            FollowupJob(lead_id=lead.id, sequence_no=1, channel=Channel.WHATSAPP, scheduled_at=NOW + timedelta(days=1)),
            FollowupJob(lead_id=lead.id, sequence_no=2, channel=Channel.EMAIL, scheduled_at=NOW + timedelta(days=2))])
        await uow.commit()
    consent = await world.crm.opt_out(world.customer, OptOutChannel.WHATSAPP, actor=ActorType.AGENT)
    assert (consent.marketing_whatsapp, consent.marketing_email, consent.cancelled_followups) == (False, True, 1)
    async with world.db.session() as s:
        statuses = dict((await s.execute(select(FollowupJob.channel, FollowupJob.status))).all())
    assert statuses == {Channel.WHATSAPP: FollowupStatus.SKIPPED, Channel.EMAIL: FollowupStatus.SCHEDULED}


async def test_only_the_account_page_turns_marketing_back_on(world: World) -> None:
    await world.crm.opt_out(world.customer, OptOutChannel.ALL, actor=ActorType.AGENT)
    p = await world.crm.profile(world.customer)
    assert (p.marketing_whatsapp, p.marketing_email) == (False, False)
    back = await world.crm.set_marketing_consent(world.customer, whatsapp=True, email=False)
    assert (back.marketing_whatsapp, back.marketing_email) == (True, False)


# ---------------------------------------------------------------- hot lead (HL-2026-07)
async def test_three_signals_open_a_hot_lead_ticket_once(world: World) -> None:
    r = await world.crm.save_preferences(world.customer, [
        _pref(F.BUDGET_TOTAL, S.STATED, 9_000_000), _pref(F.PURCHASE_TIMELINE, S.STATED, 2)],
        actor=ActorType.AGENT)                                   # budget + buying soon + recently active = 3
    hot = r.hot_lead
    assert hot.is_hot and set(hot.signals) == {"budget_stated", "buying_soon", "recently_active"}
    assert hot.ticket is not None and hot.ticket.priority is Priority.HIGH
    assert hot.ticket.sla_due_at == datetime(2026, 10, 12, 12, 0, tzinfo=CAIRO)     # 2 working hours
    again = await world.crm.save_preferences(world.customer, [_pref(F.VIEW, S.STATED, "garden")],
                                             actor=ActorType.AGENT)
    assert again.hot_lead.ticket is not None and again.hot_lead.ticket.code == hot.ticket.code   # not duplicated


async def test_two_signals_are_not_hot(world: World) -> None:
    r = await world.crm.save_preferences(world.customer, [_pref(F.BUDGET_TOTAL, S.STATED, 9_000_000)],
                                         actor=ActorType.AGENT)
    assert not r.hot_lead.is_hot and r.hot_lead.ticket is None
    assert (await world.crm.profile(world.customer)).open_tickets == ()


async def test_payment_plan_question_and_booking_are_signals(world: World) -> None:
    clock = FixedClock(NOW, CAIRO)
    async with world.db.session() as s:
        project_id = await s.scalar(select(Project.id))
    assert project_id is not None
    await SlotPlanner(world.db, clock, BookingSettings()).ensure(project_id)
    booking = BookingService(world.db, clock, BookingSettings(), hot_leads=world.hot)
    out = await booking.book(world.customer, "A-019", datetime(2026, 10, 13, 11, 0), idempotency_key="b1",
                             actor=ActorType.AGENT)
    assert out.ok
    lead = await _lead(world)
    async with UnitOfWork(world.db) as uow:                       # the agent called get_payment_plans in a chat
        conv = Conversation(lead_id=lead.id, thread_id="t-1")
        msg = Message(conversation=conv, role=MessageRole.ASSISTANT, content="...", created_at=NOW)
        msg.tool_calls.append(ToolCall(server="pricing", tool="get_payment_plans", arguments={}, result={}, ok=True,
                                       duration_ms=40))
        uow.session.add(conv)
        await uow.commit()
    hot = await world.hot.evaluate(lead.id)
    assert {"viewing_booked", "asked_payment_plans"} <= set(hot.signals)
    async with world.db.session() as s:
        n = await s.scalar(select(func.count()).select_from(Activity).where(Activity.kind == ActivityKind.BOOKING))
    assert n == 1
