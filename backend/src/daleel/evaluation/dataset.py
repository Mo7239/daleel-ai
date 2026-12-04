"""The knowledge evaluation set: questions with their gold evidence, kept PRIVATE (data/private/, git-ignored).

Each item says what a correct retrieval must bring back:
  - `evidence`: groups of acceptable sections. EVERY group must be covered; inside a group ANY section will do
    (the same fact is often in the FAQ and in the terms document). One group = a single-fact question.
  - `must_contain`: phrases the returned passages must contain between them (the facts the answer needs).
  - `expected`: found, or no_source for questions nothing approved answers (out of scope, internal-only).
The test split is never used to tune anything: it is run once, at the end, to report.
"""
from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from daleel.domain.knowledge import KnowledgeStatus


class Split(StrEnum):
    CALIBRATION = "calibration"         # tune and compare on these
    TEST = "test"                       # report on these, once — never tune


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class EvidenceRef(BaseModel):
    """One acceptable source: a section of a document (exactly as the citation names it)."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    document_code: str                  # "EXT-04"
    section: str                        # "رابعا: السداد"


class EvalItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str                             # "K07"
    split: Split
    category: str                       # direct, dialect, exact_term, multi_section, follow_up, out_of_scope, trap
    difficulty: Difficulty
    persona: str                        # regular, savvy, low_tech, franco
    conversation: tuple[str, ...] = ()  # earlier customer messages (non-empty = a follow-up)
    question: str                       # the clear standalone rewrite the agent is expected to send
    original_text: str                  # the customer's message exactly as written
    expected: KnowledgeStatus
    evidence: tuple[tuple[EvidenceRef, ...], ...] = ()
    must_contain: tuple[str, ...] = ()

    @property
    def is_follow_up(self) -> bool:
        return bool(self.conversation)

    @model_validator(mode="after")
    def _consistent(self) -> EvalItem:
        if self.expected is KnowledgeStatus.FOUND and not self.evidence:
            raise ValueError(f"{self.id}: a 'found' item needs evidence")
        if self.expected is KnowledgeStatus.NO_SOURCE and (self.evidence or self.must_contain):
            raise ValueError(f"{self.id}: a 'no_source' item has no evidence")
        if any(not group for group in self.evidence):
            raise ValueError(f"{self.id}: empty evidence group")
        return self


class EvalSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str
    description: str = ""
    items: tuple[EvalItem, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> EvalSet:
        ids = [i.id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate item ids")
        return self

    def select(self, split: Split | None) -> list[EvalItem]:
        return [i for i in self.items if split is None or i.split is split]


def load_eval_set(path: Path) -> tuple[EvalSet, str]:
    """The set and the sha256 of its file (written into every report: results are tied to the exact questions)."""
    raw = path.read_bytes()
    return EvalSet.model_validate(json.loads(raw)), hashlib.sha256(raw).hexdigest()[:16]
