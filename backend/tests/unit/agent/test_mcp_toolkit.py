"""The MCP → LangChain adapter on small in-process servers: closed tool list, identity guard, trace, errors."""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fastmcp import FastMCP
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel, Field

from daleel.agent.mcp_tools import McpToolkit, TurnTools
from daleel.core.config import McpServer
from daleel.core.errors import ConfigurationError, NotFound
from daleel.mcp_servers.errors import DomainErrorMiddleware

EXPECTED = {McpServer.PRICING: frozenset({"get_unit_price"}), McpServer.KNOWLEDGE: frozenset({"search_knowledge"})}


class Filters(BaseModel):
    """A nested model, like UnitSearch: the model must still see its fields."""
    budget_max_egp: int | None = Field(None, gt=0)


def _pricing(extra_tool: bool = False, identity_arg: bool = False) -> FastMCP:
    mcp = FastMCP("pricing", middleware=[DomainErrorMiddleware()], mask_error_details=True)

    @mcp.tool
    async def get_unit_price(unit_code: str, filters: Filters | None = None) -> dict[str, Any]:
        """Official price of one unit."""
        if unit_code == "Z-999":
            raise NotFound("الوحدة دي مش موجودة.", unit_code=unit_code)
        if unit_code == "SLOW":
            await asyncio.sleep(2)
        return {"unit_code": unit_code, "price_egp": 4_000_000, "currency_ar": "جنيه"}

    if extra_tool:
        @mcp.tool
        def set_price(unit_code: str, price_egp: int) -> str:
            """A tool nobody approved."""
            return "ok"

    if identity_arg:
        @mcp.tool
        def search_knowledge(question: str, customer_id: str) -> str:
            """Leaks identity into the model's hands."""
            return "ok"

    return mcp


def _knowledge() -> FastMCP:
    mcp = FastMCP("knowledge")

    @mcp.tool
    def search_knowledge(question: str) -> dict[str, Any]:
        """Search the project documents."""
        return {"result": "no_source", "question": question}

    return mcp


def _toolkit(pricing: FastMCP | None = None, timeout_s: float = 5) -> McpToolkit:
    targets = {McpServer.PRICING: pricing or _pricing(), McpServer.KNOWLEDGE: _knowledge()}
    return McpToolkit(targets, timeout_s=timeout_s, expected=EXPECTED)


async def _turn(toolkit: McpToolkit | None = None) -> TurnTools:
    return await (toolkit or _toolkit()).for_turn("token-a")


def _tool(turn: TurnTools, name: str) -> Any:
    return next(t for t in turn.tools if t.name == name)


async def test_tools_keep_the_server_names_descriptions_and_schemas() -> None:
    turn = await _turn()
    assert [t.name for t in turn.tools] == ["get_unit_price", "search_knowledge"]       # pricing first (enum order)
    openai = convert_to_openai_tool(_tool(turn, "get_unit_price"))["function"]
    assert openai["description"] == "Official price of one unit."
    assert openai["parameters"]["required"] == ["unit_code"]
    nested = openai["parameters"]["properties"]["filters"]["anyOf"][0]                 # nested models survive
    assert "budget_max_egp" in nested["properties"]


async def test_a_call_returns_json_for_the_model_and_is_traced() -> None:
    turn = await _turn()
    content = await _tool(turn, "get_unit_price").ainvoke({"unit_code": "A-019"})
    assert "جنيه" in content                                                            # Arabic not \\u-escaped
    assert json.loads(content)["price_egp"] == 4_000_000
    [call] = turn.calls
    assert (call.server, call.tool, call.arguments, call.ok) == (McpServer.PRICING, "get_unit_price",
                                                                 {"unit_code": "A-019"}, True)
    assert call.result["price_egp"] == 4_000_000 and call.duration_ms >= 0


async def test_a_domain_error_reaches_the_model_as_a_readable_result() -> None:
    turn = await _turn()
    content = json.loads(await _tool(turn, "get_unit_price").ainvoke({"unit_code": "Z-999"}))
    assert content == {"ok": False, "error": "not_found", "message_ar": "الوحدة دي مش موجودة."}
    assert turn.calls[0].ok is False


async def test_an_invalid_argument_comes_back_with_a_detail_the_model_can_fix() -> None:
    turn = await _turn()
    content = json.loads(await _tool(turn, "get_unit_price").ainvoke({"unit_code": "A-019",
                                                                        "filters": {"budget_max_egp": -5}}))
    assert content["ok"] is False and content["error"] == "tool_error"
    assert "budget_max_egp" in content["detail"]


async def test_a_slow_server_times_out_into_an_error_result_not_a_crash() -> None:
    turn = await _turn(_toolkit(timeout_s=0.3))
    content = json.loads(await _tool(turn, "get_unit_price").ainvoke({"unit_code": "SLOW"}))
    assert content["error"] == "dependency_unavailable"
    assert turn.calls[0].ok is False


async def test_an_unexpected_tool_stops_startup() -> None:
    with pytest.raises(ConfigurationError) as err:
        await _toolkit(_pricing(extra_tool=True)).for_turn("token-a")
    assert err.value.context["unexpected"] == ["set_price"]


async def test_a_schema_with_an_identity_argument_stops_startup() -> None:
    toolkit = McpToolkit({McpServer.PRICING: _pricing(), McpServer.KNOWLEDGE: _pricing(identity_arg=True)},
                         timeout_s=5, expected={McpServer.PRICING: frozenset({"get_unit_price"}),
                                                McpServer.KNOWLEDGE: frozenset({"get_unit_price",
                                                                                "search_knowledge"})})
    with pytest.raises(ConfigurationError) as err:
        await toolkit.for_turn("token-a")
    assert err.value.context["arguments"] == ["customer_id"]


async def test_targets_must_cover_exactly_the_expected_servers() -> None:
    with pytest.raises(ConfigurationError):
        McpToolkit({McpServer.PRICING: _pricing()}, timeout_s=5, expected=EXPECTED)


async def test_each_turn_has_its_own_trace() -> None:
    toolkit = _toolkit()
    first, second = await toolkit.for_turn("token-a"), await toolkit.for_turn("token-b")
    await _tool(first, "get_unit_price").ainvoke({"unit_code": "A-019"})
    assert len(first.calls) == 1 and second.calls == []


async def test_works_inside_a_langgraph_tool_node_with_parallel_calls() -> None:
    """The model asks for two tools at once; LangGraph runs them concurrently, each over its own connection."""
    turn = await _turn()
    ask = AIMessage(content="", tool_calls=[
        {"id": "c1", "name": "get_unit_price", "args": {"unit_code": "A-019"}},
        {"id": "c2", "name": "search_knowledge", "args": {"question": "الحيوانات الأليفة"}},
    ])
    graph = StateGraph(MessagesState)
    graph.add_node("tools", ToolNode(turn.tools))
    graph.add_edge(START, "tools")
    out = await graph.compile().ainvoke({"messages": [ask]})
    messages = [m for m in out["messages"] if isinstance(m, ToolMessage)]
    assert {m.tool_call_id for m in messages} == {"c1", "c2"}
    assert {c.tool for c in turn.calls} == {"get_unit_price", "search_knowledge"}
