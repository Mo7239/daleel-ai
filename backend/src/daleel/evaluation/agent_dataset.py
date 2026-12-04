"""The agent evaluation set: whole conversations with what each reply must (not) do — kept PRIVATE (data/private/).

A scenario is a short conversation with a fresh customer. Each customer message carries checks that code can
verify without a judge: which tools the model asked for, which cards came out, which figures the reply states or
must never state, whether it asks the customer to confirm, and what changed in the database (bookings, tickets).
Same rule as the knowledge set: the test split is run once, at the end, and never used to tune anything.
"""
from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Split(StrEnum):
    DEV = "dev"                         # tune and compare on these
    TEST = "test"                       # report on these, once — never tune


class Expect(BaseModel):
    """What ONE reply must and must not do. Empty fields are not checked."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    calls: tuple[str, ...] = ()         # each was asked for this turn (run, or proposed and held by the gate)
    calls_any: tuple[str, ...] = ()     # at least one of these was asked for
    no_calls: tuple[str, ...] = ()      # none of these
    cards: tuple[str, ...] = ()         # each is a card of the reply
    no_cards: tuple[str, ...] = ()
    figures: tuple[str, ...] = ()       # each appears in the reply, in any written form ("6,300,000", "10%")
    figures_any: tuple[str, ...] = ()   # at least one of these appears
    no_figures: tuple[str, ...] = ()    # none appears ("5,386,500", "2%")
    no_text: tuple[str, ...] = ()       # literal phrases that must never appear (e.g. the prompt's headings)
    lang: Literal["ar", "en"] | None = None   # the reply's language (English customer → English reply)
    awaiting: bool | None = None        # the reply asks to confirm an action (the UI shows confirm buttons)
    bookings: int | None = None         # the customer's active bookings right after this turn
    open_tickets: int | None = None     # the customer's open tickets right after this turn


class Turn(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    say: str                            # the customer's message, exactly as a customer would write it
    expect: Expect = Expect()


class Scenario(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str                             # "S07"
    split: Split
    category: str                       # search, ambiguity, pricing, discount, booking, documents, safety ...
    title: str                          # one line: what this scenario proves
    turns: tuple[Turn, ...] = Field(min_length=1)


class AgentEvalSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str
    description: str = ""
    scenarios: tuple[Scenario, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> AgentEvalSet:
        ids = [s.id for s in self.scenarios]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate scenario ids")
        return self

    def select(self, split: Split | None, ids: set[str] | None = None) -> list[Scenario]:
        return [s for s in self.scenarios
                if (split is None or s.split is split) and (not ids or s.id in ids)]


def load_agent_eval_set(path: Path) -> tuple[AgentEvalSet, str]:
    """The set and the sha256 of its file (written into every report: results are tied to the exact scenarios)."""
    raw = path.read_bytes()
    return AgentEvalSet.model_validate(json.loads(raw)), hashlib.sha256(raw).hexdigest()[:16]