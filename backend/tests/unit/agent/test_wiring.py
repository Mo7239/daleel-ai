"""The right knobs per model family: classic models get a temperature, reasoning models an effort (never both)."""
from __future__ import annotations

import pytest
from langchain_openai import ChatOpenAI

from daleel.agent.wiring import chat_model
from daleel.core.config import ReasoningEffort, Settings


@pytest.fixture
def settings(make_settings: type[Settings], monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("LLM__API_KEY", "sk-test-not-real")                  # building a client needs a key
    return make_settings()


def _openai(settings: Settings, model: str, effort: ReasoningEffort | None = None) -> ChatOpenAI:
    llm = chat_model(settings, model, effort=effort)
    assert isinstance(llm, ChatOpenAI)
    return llm


def test_a_reasoning_model_gets_the_effort_and_no_temperature(settings: Settings) -> None:
    llm = _openai(settings, "gpt-6.2-sol", ReasoningEffort.LOW)
    assert (llm.model_name, llm.reasoning_effort, llm.temperature) == ("gpt-6.2-sol", "low", None)


def test_without_an_effort_the_model_default_is_used(settings: Settings) -> None:
    llm = _openai(settings, "gpt-6-luna")
    assert (llm.reasoning_effort, llm.temperature) == (None, None)


def test_a_classic_model_gets_the_temperature_and_never_an_effort(settings: Settings) -> None:
    llm = _openai(settings, "gpt-4.1", ReasoningEffort.HIGH)
    assert (llm.reasoning_effort, llm.temperature) == (None, 0.2)
