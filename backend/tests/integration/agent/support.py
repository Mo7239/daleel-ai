"""Shared helpers for the agent tests: real MCP servers over HTTP, customers, tokens, and a scripted model."""
from __future__ import annotations

import asyncio
import socket
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import uvicorn
from fastmcp import FastMCP
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field, SecretStr
from qdrant_client import QdrantClient
from scripts.run_mcp import build

from daleel.agent.checkpoint import ConversationMemory
from daleel.agent.runner import TurnRunner
from daleel.core.clock import FixedClock
from daleel.core.config import McpServer, McpSettings, get_settings
from daleel.db.models import Customer
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.mcp_servers.auth import AgentTokenIssuer, AgentTokenVerifier, Caller
from daleel.mcp_servers.knowledge import build_knowledge_server
from tests.integration.knowledge_setup import index, scoped

CAIRO = ZoneInfo("Africa/Cairo")
MCP = McpSettings(service_secret=SecretStr("s" * 40), call_timeout_s=10)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def servers(db: Database, qdrant: QdrantClient) -> dict[McpServer, FastMCP]:
    """The 5 servers exactly as production builds them (knowledge with fake embeddings)."""
    settings = get_settings().model_copy(update={"mcp": MCP})
    built: dict[McpServer, FastMCP] = {s: build(s, settings, db) for s in McpServer if s is not McpServer.KNOWLEDGE}
    built[McpServer.KNOWLEDGE] = build_knowledge_server(scoped(db, index(qdrant)), auth=AgentTokenVerifier(MCP))
    return built


async def serve(apps: dict[McpServer, FastMCP]) -> tuple[dict[McpServer, str], Callable[[], Awaitable[None]]]:
    """Start every server on a free port; returns their URLs and a stop function."""
    running: list[tuple[uvicorn.Server, asyncio.Task[None]]] = []
    urls: dict[McpServer, str] = {}
    for name, mcp in apps.items():
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(mcp.http_app(), host="127.0.0.1", port=port, log_level="warning"))
        running.append((server, asyncio.create_task(server.serve())))
        urls[name] = f"http://127.0.0.1:{port}/mcp"
    for server, _ in running:                                  # wait (max 5 s each) until they accept connections
        for _ in range(100):
            if server.started:
                break
            await asyncio.sleep(0.05)

    async def stop() -> None:
        for server, _ in running:
            server.should_exit = True
        await asyncio.gather(*(task for _, task in running))

    return urls, stop


async def make_customer(db: Database, first_name: str, n: int) -> uuid.UUID:
    async with UnitOfWork(db) as uow:
        c = Customer(full_name=f"{first_name} محمد", first_name=first_name, phone_e164=f"+20101234560{n}",
                     email=f"u{n}@example.com", password_hash="x")
        uow.session.add(c)
        await uow.commit()
        return c.id


def token_for(customer_id: uuid.UUID, at: datetime | None = None) -> str:
    issuer = AgentTokenIssuer(MCP, FixedClock(at or datetime.now(UTC), CAIRO))
    return issuer.issue(Caller(customer_id=customer_id, conversation_id=uuid.uuid4()))


Script = Callable[[Sequence[BaseMessage], dict[str, Any]], Awaitable[AIMessage]]


class ScriptedModel(BaseChatModel):
    """A chat model whose every answer comes from a test's script. Records what it was shown and bound with."""
    script: Any
    seen: list[tuple[list[BaseMessage], dict[str, Any]]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self.bind(bound_tools=[t.name for t in tools], **kwargs)

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None,
                  **kwargs: Any) -> ChatResult:                                       # pragma: no cover - async only
        raise NotImplementedError

    async def _agenerate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None,
                         **kwargs: Any) -> ChatResult:
        self.seen.append((list(messages), dict(kwargs)))
        reply = await self.script(messages, kwargs)
        return ChatResult(generations=[ChatGeneration(message=reply)])


def call(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": f"call_{uuid.uuid4().hex[:8]}", "name": name, "args": args or {}}


@dataclass
class Stack:
    """A real TurnRunner wired to a scripted model (built by the `stack` fixture)."""
    runner: TurnRunner
    model: ScriptedModel
    summary_model: ScriptedModel
    memory: ConversationMemory
    graph: Any
