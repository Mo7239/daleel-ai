"""Fixtures for the agent tests: the 5 MCP servers over HTTP, Redis 8 memory, and a full TurnRunner stack."""
from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

import pytest
from qdrant_client import QdrantClient
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from daleel.agent.checkpoint import ConversationMemory, missing_redis_modules, open_memory
from daleel.agent.conversations import ConversationService
from daleel.agent.graph import build_agent_graph
from daleel.agent.mcp_tools import McpToolkit
from daleel.agent.memory import Compactor, Summarizer
from daleel.agent.runner import TurnRunner
from daleel.core.clock import SystemClock
from daleel.core.config import AgentSettings, BookingSettings, McpServer, RedisSettings, get_settings
from daleel.db.session import Database
from daleel.mcp_servers.auth import AgentTokenIssuer
from daleel.services.leads import ProjectDirectory
from daleel.services.slots import SlotPlanner
from tests.integration.agent.support import CAIRO, MCP, Script, ScriptedModel, Stack, serve, servers
from tests.integration.agent.test_chat_api import chat_api, namespace, redis  # noqa: F401  (shared fixtures)


@pytest.fixture
def qdrant() -> Iterator[QdrantClient]:
    client = QdrantClient(location=":memory:")
    yield client
    client.close()


@pytest.fixture
async def urls(seeded_db: Database, qdrant: QdrantClient) -> AsyncIterator[dict[McpServer, str]]:
    found, stop = await serve(servers(seeded_db, qdrant))
    yield found
    await stop()


@pytest.fixture
async def redis_settings() -> AsyncIterator[RedisSettings]:
    settings = get_settings().redis
    probe = Redis.from_url(settings.url(settings.checkpoint_db))
    try:
        await probe.ping()
        if await missing_redis_modules(probe):
            pytest.fail("Redis is running without JSON + Search: start the redis:8 image")
    except (RedisConnectionError, OSError):
        pytest.skip("Redis is not running")
    finally:
        await probe.aclose()
    yield settings


@pytest.fixture
async def memory(redis_settings: RedisSettings) -> AsyncIterator[ConversationMemory]:
    async with open_memory(redis_settings) as mem:
        yield mem


@pytest.fixture
async def stack(seeded_db: Database, urls: dict[McpServer, str],
                memory: ConversationMemory) -> Callable[..., Stack]:
    """build(script, summary_script=..., **agent_settings) → a real runner with a scripted model.

    Viewing slots for the coming days are generated first (in production a scheduled job does it)."""
    await SlotPlanner(seeded_db, SystemClock(CAIRO), BookingSettings()).ensure(
        await ProjectDirectory(seeded_db, "DALEEL").project_id())

    def build(script: Script, summary_script: Script | None = None, **overrides: Any) -> Stack:
        settings = AgentSettings(**overrides)
        model = ScriptedModel(script=script)
        summary_model = ScriptedModel(script=summary_script or script)
        graph = build_agent_graph(model, settings, memory.saver)
        clock = SystemClock(CAIRO)
        conversations = ConversationService(seeded_db, ProjectDirectory(seeded_db, "DALEEL"),
                                            AgentTokenIssuer(MCP, clock))
        runner = TurnRunner(conversations=conversations, toolkit=McpToolkit(urls, timeout_s=10), graph=graph,
                            memory=memory, compactor=Compactor(graph, Summarizer(summary_model), seeded_db, settings),
                            db=seeded_db, clock=clock, settings=settings)
        return Stack(runner=runner, model=model, summary_model=summary_model, memory=memory, graph=graph)

    return build
