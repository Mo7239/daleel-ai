"""CRM MCP server: the customer's profile, what they want, their opinion of units, handoffs (open / cancel) and
opt-out.

Identity comes from the token (`caller()`); the profile never contains phone, email or full name.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from daleel.domain.crm import (
    ConsentView,
    CustomerProfile,
    HandoffOutcome,
    OptOutChannel,
    PreferenceUpdate,
    SavePreferencesResult,
    TicketView,
    UnitFeedbackView,
)
from daleel.domain.enums import ActorType, FeedbackReason, HandoffReason, UnitFeedback
from daleel.mcp_servers.auth import CallerProvider, current_caller, members_only
from daleel.mcp_servers.errors import DomainErrorMiddleware
from daleel.mcp_servers.types import READ_ONLY, TicketCode, UnitCode
from daleel.services.crm import CrmService

_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


class AgentHandoffReason(StrEnum):
    """Reasons the AGENT may hand off for. `hot_lead` is decided by the system rule, never by the model."""
    HUMAN_REQUESTED = HandoffReason.HUMAN_REQUESTED.value
    COMPLAINT = HandoffReason.COMPLAINT.value
    DISCOUNT_REQUEST = HandoffReason.DISCOUNT_REQUEST.value
    LEGAL_QUESTION = HandoffReason.LEGAL_QUESTION.value
    PRICE_CONFLICT = HandoffReason.PRICE_CONFLICT.value
    NO_SOURCE = HandoffReason.NO_SOURCE.value
    DATA_DELETION = HandoffReason.DATA_DELETION.value


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True)
    instruction: str


class ProfileResult(_Result):
    profile: CustomerProfile


class SavePreferencesToolResult(_Result):
    result: SavePreferencesResult


class UnitFeedbackResult(_Result):
    feedback: UnitFeedbackView


class HandoffResult(_Result):
    outcome: HandoffOutcome


class CancelTicketResult(_Result):
    ticket: TicketView


class OptOutResult(_Result):
    consent: ConsentView


def _profile_instruction(p: CustomerProfile) -> str:
    rules = (["This visitor has not signed up yet (a guest): there is no name to use."] if p.is_guest
             else ["Address the customer by first name only."])
    rules += [
             "Never ask again about a field whose status is dont_care or declined.",
              "Never re-offer a unit the customer rejected."]
    if p.missing_required:
        rules.append("Still worth asking (one at a time, naturally): "
                     + ", ".join(f.value for f in p.missing_required) + ".")
    return " ".join(rules)


def build_crm_server(crm: CrmService, *, auth: AuthProvider | None = None,
                     caller: CallerProvider = current_caller) -> FastMCP:
    mcp = FastMCP(
        name="daleel-crm",
        instructions="What Daleel knows about the signed-in customer, handoffs to sales reps and opt-out.",
        auth=auth,
        middleware=[DomainErrorMiddleware()],
        mask_error_details=True,
    )

    @mcp.tool(annotations=READ_ONLY)
    async def get_customer_profile() -> ProfileResult:
        """First name, consent, stage, known preferences, units shown and open tickets. Read at conversation start."""
        profile = await crm.profile(caller().customer_id)
        return ProfileResult(profile=profile, instruction=_profile_instruction(profile))

    @mcp.tool(annotations=_WRITE)
    async def save_preferences(
        updates: Annotated[list[PreferenceUpdate], Field(min_length=1, max_length=13)],
    ) -> SavePreferencesToolResult:
        """Save what the customer just told you about their needs. Use status dont_care / declined when they say it
        doesn't matter / won't say; needs_choice when two wishes conflict (e.g. garden + high floor)."""
        result = await crm.save_preferences(caller().customer_id, updates, actor=ActorType.AGENT)
        notes = ["Saved."]
        if result.ignored:
            notes.append("Kept what the customer said earlier for: " + ", ".join(f.value for f in result.ignored)
                         + " (a guess never overwrites a statement; ask the customer if unsure).")
        if result.hot_lead.ticket is not None:          # the team is notified; the customer isn't told unprompted
            notes.append("The sales team was notified to call this customer. Do NOT mention it unless the customer "
                         "asks whether someone will contact them; then say a sales rep will call soon — no ticket "
                         "code, no exact time, and never call the customer 'hot'.")
        return SavePreferencesToolResult(result=result, instruction=" ".join(notes))

    @mcp.tool(annotations=_WRITE)
    async def record_unit_feedback(unit_code: UnitCode, feedback: UnitFeedback,
                                   reason: FeedbackReason = FeedbackReason.NONE) -> UnitFeedbackResult:
        """Record that a unit was shown, liked or rejected (with the reason, e.g. price)."""
        view = await crm.record_unit_feedback(caller().customer_id, unit_code, feedback, reason,
                                              actor=ActorType.AGENT)
        note = ("Do not offer this unit again." if view.feedback is UnitFeedback.REJECTED else "Recorded.")
        return UnitFeedbackResult(feedback=view, instruction=note)

    @mcp.tool(annotations=_WRITE)
    async def request_handoff(
        reason: AgentHandoffReason,
        summary_ar: Annotated[str, Field(min_length=10, max_length=1000,
                                         description="Short Arabic summary for the sales rep (what the customer "
                                                     "wants). No phone numbers or emails.")],
    ) -> HandoffResult:
        """Hand the customer to a human sales rep — only after the customer agreed to it (the first call only
        proposes; see needs_confirmation). Keep helping with general questions afterwards."""
        who = members_only(caller())
        cid = who.conversation_id or who.customer_id
        outcome = await crm.request_handoff(who.customer_id, HandoffReason(reason.value), summary_ar,
                                            key=f"{cid}:handoff:{reason.value}", actor=ActorType.AGENT)
        t = outcome.ticket
        if t.reason is HandoffReason.DATA_DELETION:          # not a sales matter: the specialised department does it
            note = (f"Tell the customer: request {t.code} is with القسم المختص (not a sales rep). Their data will be "
                    f"deleted within {crm.deletion_days} days, and the department may contact them by "
                    f"{t.sla_due_at:%Y-%m-%d %H:%M} (Cairo) to confirm it is them. Never say it is already deleted.")
        else:
            note = (f"Tell the customer: ticket {t.code}, a sales rep will contact them by "
                    f"{t.sla_due_at:%Y-%m-%d %H:%M} (Cairo). Never promise a discount or an outcome.")
        if outcome.already_open:
            note = "This request is already open. " + note
        return HandoffResult(outcome=outcome, instruction=note)

    @mcp.tool(annotations=_WRITE)
    async def cancel_ticket(ticket_code: TicketCode) -> CancelTicketResult:
        """Cancel one of the customer's open requests to a sales rep (codes are in the profile's open_tickets),
        after the customer confirmed. A request a rep already picked up can't be cancelled here."""
        view = await crm.cancel_ticket(members_only(caller()).customer_id, ticket_code, actor=ActorType.AGENT)
        return CancelTicketResult(ticket=view, instruction=(
            f"Confirm briefly that request {view.code} is cancelled and no sales rep will contact them about it. "
            "Offer to help with anything else."))

    @mcp.tool(annotations=_WRITE)
    async def opt_out(channel: OptOutChannel = OptOutChannel.ALL) -> OptOutResult:
        """Stop marketing messages (whatsapp, email or all) — when the customer asks to stop being contacted.
        Turning messages back ON is only possible from the account settings page."""
        consent = await crm.opt_out(members_only(caller()).customer_id, channel, actor=ActorType.AGENT)
        return OptOutResult(consent=consent, instruction=(
            "Confirm briefly that they won't receive marketing messages any more, and that they can change this "
            "from their account settings. Do not try to change their mind."))

    return mcp
