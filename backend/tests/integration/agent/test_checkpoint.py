"""Conversation memory on the real Redis 8 from your .env: per-thread history, isolation, restart, expiry, size.

Skipped when Redis is not running. Fails (on purpose) when it runs without JSON + Search, e.g. redis:7.4-alpine.
"""
from __future__ import annotations

import uuid
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph

from daleel.agent.checkpoint import ConversationMemory, open_memory
from daleel.core.config import RedisSettings


def _echo_graph(saver: BaseCheckpointSaver[Any]) -> CompiledStateGraph[Any, Any, Any, Any]:
    """A stand-in for the agent: answers every message with how many messages it remembers."""
    def reply(state: MessagesState) -> dict[str, list[AIMessage]]:
        return {"messages": [AIMessage(content=f"remember {len(state['messages'])}")]}

    graph = StateGraph(MessagesState)
    graph.add_node("reply", reply)
    graph.add_edge(START, "reply")
    return graph.compile(checkpointer=saver)


async def _say(graph: CompiledStateGraph[Any, Any, Any, Any], thread: str, text: str) -> str:
    out = await graph.ainvoke({"messages": [HumanMessage(content=text)]}, {"configurable": {"thread_id": thread}})
    return str(out["messages"][-1].content)


async def _thread_bytes(memory: ConversationMemory, thread: str) -> int:
    return sum([await memory.redis.memory_usage(k) or 0 async for k in memory.redis.scan_iter(match=f"*{thread}*")])


async def test_each_conversation_remembers_only_its_own_messages(memory: ConversationMemory) -> None:
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    graph = _echo_graph(memory.saver)
    try:
        assert await _say(graph, a, "عاوز شقة أوضتين") == "remember 1"
        assert await _say(graph, a, "في حدود 4 مليون") == "remember 3"           # its own 2 + the first reply
        assert await _say(graph, b, "السلام عليكم") == "remember 1"              # B never sees A
    finally:
        await memory.forget(a)
        await memory.forget(b)


async def test_memory_survives_a_restart_of_the_agent_process(redis_settings: RedisSettings) -> None:
    thread = str(uuid.uuid4())
    async with open_memory(redis_settings) as memory:
        await _say(_echo_graph(memory.saver), thread, "أول رسالة")
    async with open_memory(redis_settings) as memory:                            # a new process, same Redis
        try:
            assert await _say(_echo_graph(memory.saver), thread, "تاني رسالة") == "remember 3"
        finally:
            await memory.forget(thread)


async def test_the_checkpoint_expires_after_the_configured_days(memory: ConversationMemory,
                                                                redis_settings: RedisSettings) -> None:
    thread = str(uuid.uuid4())
    try:
        await _say(_echo_graph(memory.saver), thread, "رسالة")
        keys = [k async for k in memory.redis.scan_iter(match=f"checkpoint:{thread}:*")]
        ttls = [await memory.redis.ttl(k) for k in keys]
        limit = redis_settings.checkpoint_ttl_days * 86_400
        assert keys and all(limit - 120 < t <= limit for t in ttls)
    finally:
        await memory.forget(thread)


async def test_finished_writes_are_dropped_so_the_size_stays_flat(memory: ConversationMemory) -> None:
    """The shallow saver keeps one checkpoint but leaves every step's writes; we delete them after each turn."""
    thread = str(uuid.uuid4())
    graph = _echo_graph(memory.saver)
    try:
        await _say(graph, thread, "رسالة")
        assert await memory.drop_finished_writes(thread) > 0
        assert [k async for k in memory.redis.scan_iter(match=f"checkpoint_write:{thread}:*")] == []
        assert await _say(graph, thread, "رسالة تانية") == "remember 3"         # nothing needed was deleted
    finally:
        await memory.forget(thread)


async def test_forgetting_a_thread_deletes_it(memory: ConversationMemory) -> None:
    thread = str(uuid.uuid4())
    graph = _echo_graph(memory.saver)
    await _say(graph, thread, "رسالة")
    await memory.forget(thread)
    assert await _thread_bytes(memory, thread) == 0
    assert await _say(graph, thread, "من الأول") == "remember 1"
    await memory.forget(thread)
