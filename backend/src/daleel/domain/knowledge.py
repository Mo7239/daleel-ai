"""Knowledge-search DTOs: what the agent sends to `search_knowledge` and what comes back.

The agent sends the customer's need twice — rewritten as a clear question, and in the customer's own words —
so a search catches both a well-phrased match and the customer's exact wording (dialect, shorthand).
"""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Question = Annotated[str, Field(min_length=2, max_length=500,
                                description="The customer's need rewritten as ONE clear, standalone question "
                                            "(resolve pronouns from the conversation).")]
OriginalText = Annotated[str | None, Field(max_length=1000,
                                           description="The customer's message exactly as written, ONLY when it "
                                                       "makes sense on its own. Omit it for follow-ups that depend "
                                                       "on earlier messages ('and after signing?', 'what about "
                                                       "the third one?') and when it equals the question.")]


class KnowledgeQuery(BaseModel):
    """Input: one search request from the agent."""
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    question: Question                  # "هل مسموح بالحيوانات الأليفة في المشروع؟"
    original_text: OriginalText = None  # "ينفع أجيب الكلب معايا؟"

    def texts(self) -> list[str]:
        """The distinct texts to search with (one search when both say the same thing)."""
        out = [self.question]
        if self.original_text and " ".join(self.original_text.split()) != " ".join(self.question.split()):
            out.append(self.original_text)
        return out


class KnowledgeStatus(StrEnum):
    FOUND = "found"                     # at least one approved passage is close enough to answer from
    NO_SOURCE = "no_source"             # nothing approved answers this: never guess


class Citation(BaseModel):
    """Where a passage comes from — what the agent tells the customer ("حسب الأسئلة الشائعة")."""
    model_config = ConfigDict(frozen=True)

    document: str                       # document title, e.g. "الأسئلة الشائعة"
    document_code: str                  # "EXT-03" (always an external document)
    section: str | None                 # "هل مسموح بالحيوانات الأليفة؟" or "أولا: الحجز"
    page: int | None                    # 1-based page the passage starts on
    version: str                        # version label of the live version, e.g. "1.0"


class Passage(BaseModel):
    """Output item: one approved passage, read from MySQL (never from the vector store)."""
    model_config = ConfigDict(frozen=True)

    text: str                           # the passage as written in the document
    citation: Citation
    score: float                        # cosine similarity 0-1 (higher = closer); for logs and calibration


class KnowledgeResult(BaseModel):
    """Output: the answer to one search."""
    model_config = ConfigDict(frozen=True)

    status: KnowledgeStatus
    passages: tuple[Passage, ...] = ()  # best first; empty when status is no_source


# ------------------------------------------------------------------ one project's answer (the agent phase)
class ProjectAnswer(BaseModel):
    """What ONE project's documents say. Several projects → several answers, never one mixed answer."""
    model_config = ConfigDict(frozen=True)

    project_code: str                   # "RM"
    project_name_ar: str                # "روضة المنصورة" — the reply names it ("في روضة المنصورة، ...")
    market: str                         # "sale" / "rent" / "land"
    applies_to: tuple[str, ...] = ()    # the units asked about that are in this project ("RM-004")
    result: KnowledgeResult


class ProjectChoice(BaseModel):
    """A project the customer can be asked to choose (which one did they mean?)."""
    model_config = ConfigDict(frozen=True)

    project_code: str
    project_name_ar: str
    market: str
    place_ar: str                       # "المنصورة، الدقهلية"


class KnowledgeScope(StrEnum):
    """How the server chose the project(s) a question is answered from."""
    UNITS = "units"                     # the projects of the units named
    PROJECT = "project"                 # the project named
    CUSTOMER = "customer"               # the project the customer chose before (CRM)
    ONLY = "only"                       # the only project with documents
    OVERVIEW = "overview"               # not known: every project with documents, side by side
    ASK = "ask"                         # not known, and too many projects to answer for: ask


class ScopedKnowledge(BaseModel):
    """Output of a project-scoped search: one answer per project asked about — or, when it isn't known which
    project the customer means, every project's answer side by side (a few projects) or the projects to ask about
    (`choose_from`, many projects) and no answer."""
    model_config = ConfigDict(frozen=True)

    scope: KnowledgeScope = KnowledgeScope.UNITS
    answers: tuple[ProjectAnswer, ...] = ()
    choose_from: tuple[ProjectChoice, ...] = ()
