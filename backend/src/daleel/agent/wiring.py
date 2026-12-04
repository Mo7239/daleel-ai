"""Builds the whole agent from settings — one place, used by the terminal chat now and the API later."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from daleel.agent.checkpoint import open_memory
from daleel.agent.conversations import ConversationService
from daleel.agent.graph import build_agent_graph
from daleel.agent.guard import EchoJudge, ReplyGuard
from daleel.agent.mcp_tools import McpToolkit
from daleel.agent.memory import Compactor, Summarizer
from daleel.agent.runner import TurnRunner
from daleel.core.clock import SystemClock
from daleel.core.config import ReasoningEffort, Settings
from daleel.db.session import Database
from daleel.mcp_servers.auth import AgentTokenIssuer
from daleel.services.leads import ProjectDirectory

_REASONING = ("o1", "o3", "o4", "gpt-5", "gpt-6")       # reasoning models: no temperature, an effort instead
SHUTDOWN_DRAIN_S = 30                                     # background summaries get this long when the app stops


def chat_model(settings: Settings, model: str, *, effort: ReasoningEffort | None = None) -> BaseChatModel:
    """An OpenAI chat model with the right knobs: temperature for classic models, reasoning effort for the others."""
    llm = settings.llm
    extra: dict[str, Any] = {}
    if not model.startswith(_REASONING):
        extra["temperature"] = settings.agent.temperature
    elif effort is not None:
        extra["reasoning_effort"] = effort.value
    return ChatOpenAI(model=model, api_key=llm.api_key, timeout=llm.timeout_s, max_retries=llm.max_retries, **extra)


@asynccontextmanager
async def open_agent(settings: Settings, db: Database, *, model: BaseChatModel | None = None,
                     summary_model: BaseChatModel | None = None) -> AsyncIterator[TurnRunner]:
    """A ready TurnRunner (memory open, graph compiled). Pass models only in tests.

    The small summary model has two easy jobs: compacting long conversations, and judging whether a figure only the
    customer said is repeated as theirs or presented as a fact (the guard's echo judge). The judge answers one
    yes/no question inside every turn that needs it, so it thinks briefly (effort low): fast, and plenty for that."""
    clock = SystemClock(settings.app.tz)
    async with open_memory(settings.redis) as memory:
        agent_model = model or chat_model(settings, settings.llm.agent_model, effort=settings.agent.reasoning_effort)
        small_model = summary_model or chat_model(settings, settings.llm.summary_model)
        judge_model = summary_model or chat_model(settings, settings.llm.summary_model, effort=ReasoningEffort.LOW)
        graph = build_agent_graph(agent_model, settings.agent, memory.saver,
                                  guard=ReplyGuard(EchoJudge(judge_model)))
        summarizer = Summarizer(small_model)
        runner = TurnRunner(
            conversations=ConversationService(db, ProjectDirectory(db, settings.app.project_code),
                                              AgentTokenIssuer(settings.mcp, clock)),
            toolkit=McpToolkit.from_settings(settings.mcp), graph=graph, memory=memory,
            compactor=Compactor(graph, summarizer, db, settings.agent), db=db, clock=clock, settings=settings.agent)
        try:
            yield runner
        finally:
            await runner.drain(timeout_s=SHUTDOWN_DRAIN_S, cancel=True)   # never hang on shutdown