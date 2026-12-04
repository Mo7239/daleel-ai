"""Actions with a real-world effect need the customer's confirmation in a LATER message — enforced in code.

The model proposes (first call → nothing happens, it gets `needs_confirmation`), the customer answers, and only
then the same call runs. This closes: "book anything quickly, don't ask me", a misread "Thursday" (the customer
sees the exact date first), a ticket nobody asked for, and two bookings fired in one turn.

"The same call" means the same KEY arguments: the unit and time of a booking, the reason of a ticket. A ticket's
free-text summary may be re-worded between the two calls; its reason may not.
Several proposals can wait at once (a viewing AND a ticket), each confirmed on its own.
Safe-direction writes (opt_out, save_preferences, record_unit_feedback) are not gated.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from daleel.agent.state import PendingWrite

GATE_KEYS: Mapping[str, tuple[str, ...]] = {          # gated tool → the arguments the customer confirms
    "book_viewing": ("unit_code", "starts_at"),
    "reschedule_viewing": ("booking_code", "new_starts_at"),
    "cancel_viewing": ("booking_code",),
    "request_handoff": ("reason",),
    "cancel_ticket": ("ticket_code",),
}
GATED_TOOLS = frozenset(GATE_KEYS)
PENDING_TTL_TURNS = 2           # a proposal not confirmed within 2 turns is forgotten
MAX_PENDING = 4                 # more waiting proposals than this: the oldest is dropped

NEEDS_CONFIRMATION_INSTRUCTION = (
    "NOTHING WAS DONE YET. In your reply, tell the customer exactly what you are about to do (unit, day, date and "
    "time in Cairo; which booking; or that a sales rep will contact them about this), ask them to confirm, and set "
    "awaiting_confirmation=true. Call the same tool with the same arguments only after they confirm in their NEXT "
    "message.")


@dataclass(frozen=True, slots=True)
class GateDecision:
    run: bool                                   # True = execute now
    pending: list[PendingWrite]                 # what the state should remember after this call


def _value(v: Any) -> str:
    """One spelling per value: "a-019 " = "A-019", "2026-11-21T11:00+02:00" = "2026-11-21T11:00:00+02:00"."""
    text = str(v).strip()
    try:
        return datetime.fromisoformat(text).isoformat()
    except ValueError:
        return text.upper()


def _key(tool: str, arguments: Mapping[str, Any]) -> tuple[str, ...]:
    return (tool, *(_value(arguments.get(k, "")) for k in GATE_KEYS[tool]))


def decide(tool: str, arguments: dict[str, Any], pending: Sequence[PendingWrite], turn: int) -> GateDecision:
    """Run it, or propose it. Never runs on the turn it was first proposed in."""
    waiting = list(pending)
    if tool not in GATED_TOOLS:
        return GateDecision(run=True, pending=waiting)
    key = _key(tool, arguments)
    same = [p for p in waiting if p["tool"] == tool and _key(tool, p["arguments"]) == key]
    others = [p for p in waiting if p not in same]
    if any(p["turn"] < turn for p in same):                         # proposed earlier, confirmed now
        return GateDecision(run=True, pending=others)
    proposal = PendingWrite(tool=tool, arguments=dict(arguments), turn=same[0]["turn"] if same else turn)
    return GateDecision(run=False, pending=[*others, proposal][-MAX_PENDING:])


def expire(pending: Sequence[PendingWrite], turn: int) -> list[PendingWrite]:
    """Forget proposals the customer never confirmed."""
    return [p for p in pending if turn - p["turn"] <= PENDING_TTL_TURNS]


def needs_confirmation(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The tool result the model gets instead of the action."""
    return {"ok": False, "status": "needs_confirmation", "action": tool, "arguments": arguments,
            "instruction": NEEDS_CONFIRMATION_INSTRUCTION}
