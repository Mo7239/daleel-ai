"""Codes are found wherever the model writes them — also glued to an Arabic prefix ("وC-414"), seen in a real chat
where the second unit of a reply got no card."""
from __future__ import annotations

from daleel.agent.codes import unit_codes_in
from daleel.agent.memory import strip_numbers


def test_a_code_glued_to_an_arabic_prefix_is_found() -> None:
    reply = "فيه شقتين: C-121 بسعر 6,300,000 جنيه، وC-414 بسعر 6,340,000 جنيه، ولـE-309 كمان"
    assert unit_codes_in(reply) == ["C-121", "C-414", "E-309"]


def test_markdown_and_brackets_around_a_code_are_fine() -> None:
    assert unit_codes_in("شوف **E-309** و(B-418) و«A-019».") == ["E-309", "B-418", "A-019"]


def test_longer_tokens_are_not_unit_codes() -> None:
    assert unit_codes_in("كود الحجز B-BMVFV8 والتذكرة T-FPW9VM ورقم AB-1234 وC-4145") == []


def test_the_summary_keeps_a_glued_code_whole_and_removes_the_figures() -> None:
    assert strip_numbers("اتعرض عليه وC-414 بـ 6,340,000") == "اتعرض عليه وC-414 بـ [رقم]"


def test_codes_of_projects_with_their_own_prefix() -> None:
    """The agent phase: a project's own prefix (RR-001, MG-012) is a unit code too; a document code is not."""
    assert unit_codes_in("قارن RR-001 بـ وMG-012 وC-121، حسب EXT-03") == ["RR-001", "MG-012", "C-121"]
    assert unit_codes_in("ABCD-001 وRR-0012") == []
