"""What the tools tell the agent to do in the agent phase: one answer per project never mixed, an overview when the
customer hasn't picked a project, the general picture when their governorate has nothing, and rent / land rules."""
from __future__ import annotations

from daleel.domain.knowledge import (
    KnowledgeResult,
    KnowledgeScope,
    KnowledgeStatus,
    ProjectAnswer,
    ProjectChoice,
    ScopedKnowledge,
)
from daleel.domain.listings import RentalResult
from daleel.mcp_servers.catalog import _RENT_RULE, _listing_instruction
from daleel.mcp_servers.knowledge import NO_SOURCE_INSTRUCTION, instruction_for

FOUND = KnowledgeResult(status=KnowledgeStatus.FOUND)
NONE = KnowledgeResult(status=KnowledgeStatus.NO_SOURCE)


def _answer(code: str, name: str, result: KnowledgeResult, *units: str) -> ProjectAnswer:
    return ProjectAnswer(project_code=code, project_name_ar=name, market="sale", applies_to=units, result=result)


def test_one_project_is_named_with_the_answer() -> None:
    text = instruction_for(ScopedKnowledge(scope=KnowledgeScope.UNITS,
                                           answers=(_answer("RM", "روضة المنصورة", FOUND, "RM-004"),)))
    assert "روضة المنصورة's documents" in text and "pricing tools" in text


def test_several_projects_are_answered_apart_and_never_borrow() -> None:
    text = instruction_for(ScopedKnowledge(scope=KnowledgeScope.UNITS, answers=(
        _answer("DALEEL", "دليل", FOUND, "C-121"), _answer("RH", "ريحانة", NONE, "RH-004"))))
    assert "Never apply one project's passage to a unit of another project" in text
    assert "never borrow another project's answer" in text


def test_an_overview_when_no_project_is_picked_and_no_source_when_none_answers() -> None:
    both = (_answer("DALEEL", "دليل", FOUND), _answer("RH", "ريحانة", NONE))
    assert "ask which project interests them" in instruction_for(
        ScopedKnowledge(scope=KnowledgeScope.OVERVIEW, answers=both))
    nothing = (_answer("DALEEL", "دليل", NONE), _answer("RH", "ريحانة", NONE))
    assert instruction_for(ScopedKnowledge(scope=KnowledgeScope.OVERVIEW, answers=nothing)) == NO_SOURCE_INSTRUCTION
    ask = ScopedKnowledge(scope=KnowledgeScope.ASK, choose_from=(
        ProjectChoice(project_code="RH", project_name_ar="ريحانة", market="rent", place_ar="المنصورة، الدقهلية"),))
    assert "Do NOT answer" in instruction_for(ask)


def test_nothing_in_their_governorate_gives_the_general_picture() -> None:
    empty = RentalResult(project_scope=None, governorate_scope="كفر الشيخ", total_matches=0, projects_not_shown=(),
                         excluded_rejected=0, excluded_unpriced=0, groups=())
    text = _listing_instruction(empty, _RENT_RULE)
    assert "Nothing matches in كفر الشيخ" in text and "no unit codes, no figures" in text
    assert "governorate=dont_care" in text and "في الشهر" in text and "NO payment plans" in text
