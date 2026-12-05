"""What the agent graph remembers (State, checkpointed in Redis) and what one turn carries (TurnContext, never
checkpointed).

The state holds only conversation mechanics. Durable facts about the customer (preferences, units shown or
rejected, tickets) are NOT here: they live in MySQL and are re-read every turn, so a summary can never lose them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from daleel.agent.conversations import ChatSession
from daleel.agent.mcp_tools import TurnTools
from daleel.agent.status import StatusFeed
from daleel.domain.crm import CustomerProfile


class PendingWrite(TypedDict):
    """An action the model proposed and the customer has not confirmed yet."""
    tool: str                                   # "book_viewing", "request_handoff", "cancel_ticket" ...
    arguments: dict[str, Any]                   # what the model sent: {"unit_code": "E-210", "starts_at": "..."}
    turn: int                                   # the turn it was proposed in


class SeenUnit(TypedDict):
    """A unit carded in THIS conversation, in the order first shown (the agent phase: "أول وحدة سألتك عليها")."""
    code: str                                   # "C-121"
    turn: int                                   # the customer's message it was first shown in


class AgentState(TypedDict, total=False):
    """Checkpointed per conversation (Redis, shallow). Kept small: pruned to the last turns after each turn."""
    messages: Annotated[list[AnyMessage], add_messages]
    summary: str                                # older turns, in words, WITHOUT numbers (numbers are re-fetched)
    turn: int                                   # 1, 2, 3 ... (incremented by load_context)
    pending_writes: list[PendingWrite]          # proposals waiting for the customer's "أيوه" (write_gate)
    last_cards: list[str]                       # unit codes of the last reply ("the second one", "the cheaper")
    seen_units: list[SeenUnit]                  # every unit carded in this chat, oldest first (never summarised)


@dataclass(frozen=True, slots=True)
class ProjectInfo:
    """A registered project the agent may talk about (from the DB, never hardcoded)."""
    code: str                                   # "DALEEL"
    name_ar: str                                # "دليل"
    location_ar: str                            # "العاصمة الإدارية الجديدة"
    market: str = "sale"                        # sale / rent / land (the agent phase)
    governorate: str = ""                       # its code, e.g. "dakahlia" (what save_preferences takes)
    governorate_ar: str = ""                    # "الدقهلية"


@dataclass(frozen=True, slots=True)
class TourSpot:
    """Where the customer is in a unit's 3D tour while writing (batch T1b): sent by the page with the message, only
    its shape checked here — the tools check the unit and the room against the real plan."""
    unit_code: str                              # "A-514"
    room: str                                   # the room key they stand in: "kitchen"
    facing: float                               # where they look: the 360° u (0..1; 0 east, 0.25 south)


@dataclass(slots=True)
class TurnContext:
    """Everything ONE turn needs that must never be checkpointed: identity-bound tools, fresh facts, the clock."""
    session: ChatSession                        # which conversation / customer (from the verified login)
    tools: TurnTools                            # the 22 tools bound to THIS turn's token, + the call trace
    now: datetime                               # Cairo time, fixed for the whole turn
    projects: tuple[ProjectInfo, ...]
    profile: CustomerProfile | None = None      # filled by load_context (first name only — no phone / email)
    steps: int = 0                              # model calls made in this turn
    tool_calls: int = 0                         # tool calls the MODEL asked for in this turn (executed or not)
    requested: list[str] = field(default_factory=list)   # their names, in order ("search_units", "book_viewing"...)
    cards: list[str] = field(default_factory=list)   # unit codes shown as cards in this turn's reply
    awaiting_confirmation: bool = False         # the reply asks the customer to confirm a proposed action
    suggestions: list[str] = field(default_factory=list)   # 0-3 quick replies under the reply (checked by the guard)
    notes: list[str] = field(default_factory=list)   # incidents for the trace (limits hit, fallbacks...)
    status: StatusFeed = field(default_factory=StatusFeed)   # "بدوّرلك…" lines for the chat screen (no-op if unused)
    spot: TourSpot | None = None                # the customer is in a unit's 3D tour (batch T1b)
