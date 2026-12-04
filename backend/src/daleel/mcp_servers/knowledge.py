"""Knowledge MCP server: answers questions from each project's APPROVED customer documents only.

One tool. The agent sends the question twice (clear rewrite + the customer's words) and WHICH units (or project)
it is about. The server finds each unit's project and answers once per project — never mixing them — with the best
approved passages and their citations, or `no_source`, plus an instruction telling the agent what to do with it.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from pydantic import BaseModel, ConfigDict, Field

from daleel.domain.knowledge import (
    KnowledgeQuery,
    KnowledgeScope,
    KnowledgeStatus,
    OriginalText,
    ProjectAnswer,
    ProjectChoice,
    Question,
    ScopedKnowledge,
)
from daleel.mcp_servers.auth import Caller, current_caller
from daleel.mcp_servers.errors import DomainErrorMiddleware
from daleel.mcp_servers.types import READ_ONLY, UnitCode
from daleel.services.project_knowledge import MAX_SCOPE_UNITS, ProjectKnowledge

FOUND_INSTRUCTION = (
    "Answer ONLY from these passages, in the customer's dialect, and say which document you used "
    "(e.g. 'حسب الأسئلة الشائعة'). If the passages do not actually answer the question, treat it as no_source. "
    "Policy figures in a passage (fees, percentages, deposits, dates) may be quoted as written. A specific unit's "
    "price, installment, total or down payment must come from the pricing tools, never from a passage."
)
NO_SOURCE_INSTRUCTION = (
    "No approved document answers this. Do NOT guess and do NOT answer from general knowledge. Tell the customer "
    "honestly that this information is not available right now, and offer a related thing you CAN help with. "
    "Never promise to get back to them."
)
PER_PROJECT_INSTRUCTION = (
    "Each answer is ONE project's documents, and projects have different policies. Name the project in every "
    "sentence that gives a policy, together with the unit(s) it applies to (\"بالنسبة لـ C-121 في دليل…\"). Never "
    "apply one project's passage to a unit of another project, and never merge two projects' figures into one."
)
OVERVIEW_INSTRUCTION = (
    "The customer hasn't picked a project, so every project with documents answered. Give each project's answer in "
    "ONE short line named by the project (skip a project whose status is no_source), then ask which project "
    "interests them. If every project is no_source, follow the no_source rule."
)
ASK_INSTRUCTION = (
    "It is not clear which project the customer means and there are too many to answer for. Do NOT answer: ask "
    "which project (name them with their place from choose_from), or which unit, then search again with its code."
)


class SearchKnowledgeResult(BaseModel):
    """What the agent receives: one answer per project (or the projects to ask about) plus what to do with it."""
    model_config = ConfigDict(frozen=True)
    scope: KnowledgeScope
    answers: tuple[ProjectAnswer, ...] = ()
    choose_from: tuple[ProjectChoice, ...] = ()
    instruction: str


def instruction_for(found: ScopedKnowledge) -> str:
    if found.scope is KnowledgeScope.ASK:
        return ASK_INSTRUCTION
    answered = [a for a in found.answers if a.result.status is KnowledgeStatus.FOUND]
    if not answered:
        return NO_SOURCE_INSTRUCTION
    if found.scope is KnowledgeScope.OVERVIEW:
        return f"{FOUND_INSTRUCTION} {PER_PROJECT_INSTRUCTION} {OVERVIEW_INSTRUCTION}"
    if len(found.answers) > 1:
        return (f"{FOUND_INSTRUCTION} {PER_PROJECT_INSTRUCTION} A project whose status is no_source: say this "
                "information isn't available for it — never borrow another project's answer.")
    return f"{FOUND_INSTRUCTION} These are {found.answers[0].project_name_ar}'s documents: say so with the answer."


def build_knowledge_server(knowledge: ProjectKnowledge, *, auth: AuthProvider | None = None,
                           caller: Callable[[], Caller] = current_caller) -> FastMCP:
    mcp = FastMCP(
        name="daleel-knowledge",
        instructions="Answer customer questions from each project's approved customer documents.",
        auth=auth,
        middleware=[DomainErrorMiddleware()],
        mask_error_details=True,
    )

    @mcp.tool(annotations=READ_ONLY)
    async def search_knowledge(
        question: Question,
        original_text: OriginalText = None,
        unit_codes: Annotated[list[UnitCode], Field(
            max_length=MAX_SCOPE_UNITS,
            description="The unit(s) the question is about: the one being discussed, or the ones in <last_cards> "
                        "when it is about them all. The server answers from each unit's own project.")] = [],  # noqa: B006
        project: Annotated[str | None, Field(
            max_length=20, description="A project code from <projects>, when the question is about a project and "
                                       "not a unit. Leave empty when you pass unit_codes.")] = None,
    ) -> SearchKnowledgeResult:
        """Search the approved customer documents of the right project(s): FAQ, booking/cancellation/transfer terms,
        rent terms, finishing specs, construction and delivery status, area guide, payment plans in general,
        additional fees, privacy policy. Not for searching units or a unit's price (use the catalog and pricing
        tools)."""
        found = await knowledge.search(KnowledgeQuery(question=question, original_text=original_text),
                                       unit_codes=unit_codes, project=project, customer_id=caller().customer_id)
        return SearchKnowledgeResult(scope=found.scope, answers=found.answers, choose_from=found.choose_from,
                                     instruction=instruction_for(found))

    return mcp
