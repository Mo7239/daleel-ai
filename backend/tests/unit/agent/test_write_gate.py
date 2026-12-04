"""Actions run only when proposed in an EARLIER turn with the same KEY arguments."""
from __future__ import annotations

from daleel.agent.state import PendingWrite
from daleel.agent.write_gate import GATED_TOOLS, decide, expire, needs_confirmation

ARGS = {"unit_code": "A-019", "starts_at": "2026-11-21T11:00:00+02:00"}
BOOKING = PendingWrite(tool="book_viewing", arguments=ARGS, turn=3)


def test_every_action_with_a_real_world_effect_is_gated() -> None:
    expected = {"book_viewing", "reschedule_viewing", "cancel_viewing", "request_handoff", "cancel_ticket"}
    assert expected == GATED_TOOLS


def test_the_first_call_only_proposes() -> None:
    d = decide("book_viewing", ARGS, [], turn=3)
    assert not d.run and d.pending == [BOOKING]


def test_the_same_call_in_the_same_turn_still_does_not_run() -> None:
    first = decide("book_viewing", ARGS, [], turn=3)
    again = decide("book_viewing", ARGS, first.pending, turn=3)
    assert not again.run and again.pending == [BOOKING]                  # still one proposal, not two


def test_the_same_call_in_a_later_turn_runs_and_clears_the_proposal() -> None:
    d = decide("book_viewing", {"unit_code": " a-019", "starts_at": "2026-11-21T11:00+02:00"}, [BOOKING], turn=4)
    assert d.run and d.pending == []                                      # same unit and time, other spelling


def test_different_key_arguments_or_tool_need_a_new_confirmation() -> None:
    assert not decide("book_viewing", {**ARGS, "starts_at": "2026-11-21T12:00:00+02:00"}, [BOOKING], turn=4).run
    assert not decide("cancel_viewing", {"booking_code": "B-4K9Q2M"}, [BOOKING], turn=4).run


def test_a_ticket_is_confirmed_by_its_reason_even_if_the_summary_is_reworded() -> None:
    proposed = decide("request_handoff", {"reason": "discount_request", "summary_ar": "العميل عاوز خصم"}, [], 5)
    assert not proposed.run
    d = decide("request_handoff", {"reason": "discount_request", "summary_ar": "كريم طالب خصم 10% على E-210"},
               proposed.pending, turn=6)
    assert d.run
    assert not decide("request_handoff", {"reason": "complaint", "summary_ar": "شكوى من التأخير"},
                      proposed.pending, turn=6).run


def test_a_viewing_and_a_ticket_can_wait_together_and_are_confirmed_separately() -> None:
    ticket = {"reason": "price_conflict", "summary_ar": "العميل سمع سعر تاني"}
    waiting = decide("request_handoff", ticket, [BOOKING], turn=3).pending
    assert len(waiting) == 2
    d = decide("request_handoff", ticket, waiting, turn=4)
    assert d.run and d.pending == [BOOKING]                               # the viewing still waits


def test_safe_tools_are_never_gated_and_keep_the_proposals() -> None:
    d = decide("opt_out", {"channel": "all"}, [BOOKING], turn=3)
    assert d.run and d.pending == [BOOKING]


def test_an_unconfirmed_proposal_expires() -> None:
    assert expire([BOOKING], 5) == [BOOKING] and expire([BOOKING], 6) == []


def test_the_model_is_told_nothing_happened() -> None:
    out = needs_confirmation("book_viewing", ARGS)
    assert out["status"] == "needs_confirmation" and out["ok"] is False
    assert "NOTHING WAS DONE YET" in out["instruction"] and "awaiting_confirmation=true" in out["instruction"]
