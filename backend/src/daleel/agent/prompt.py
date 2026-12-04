"""The system prompt (fixed, in prompts/system.md) and how a model call is assembled.

Order matters for cost: the fixed prompt comes FIRST and never changes, so the provider can cache it (OpenAI
caches identical prefixes over 1,024 tokens automatically); the per-turn context block comes after it.
"""
from __future__ import annotations

from collections.abc import Sequence
from functools import cache
from importlib.resources import files

from langchain_core.messages import BaseMessage, SystemMessage

from daleel.core.errors import ConfigurationError

MIN_PROMPT_CHARS = 2000         # the real prompt is ~13,500 characters; anything this short is a broken file

@cache
def system_prompt() -> str:
    """The agent's rules. Refuses to start with a missing, empty or truncated file: an agent without its rules
    would still answer — with no price, discount or handoff rules at all."""
    text = files("daleel.agent").joinpath("prompts/system.md").read_text(encoding="utf-8").strip()
    if len(text) < MIN_PROMPT_CHARS or "# Facts and numbers" not in text:
        raise ConfigurationError(reason="agent/prompts/system.md is empty or incomplete", chars=len(text))
    return text


def model_input(context_block: str, conversation: Sequence[BaseMessage]) -> list[BaseMessage]:
    """[fixed rules] + [fresh facts for this turn] + [the visible conversation]."""
    return [SystemMessage(content=system_prompt()), SystemMessage(content=context_block), *conversation]
