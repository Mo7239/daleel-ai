"""The pricing MCP server as the agent sees it (in-memory client, real seeded MySQL, no network, no LLM)."""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from daleel.core.clock import FixedClock
from daleel.db.session import Database
from daleel.mcp_servers.pricing import build_pricing_server
from daleel.services.pricing import PricingService

CAIRO = ZoneInfo("Africa/Cairo")


@pytest.fixture
async def client(seeded_db: Database) -> AsyncIterator[Client[Any]]:
    clock = FixedClock(datetime(2026, 10, 12, 12, 0, tzinfo=CAIRO), CAIRO)
    async with Client(build_pricing_server(PricingService(seeded_db, clock))) as c:
        yield c


async def _call(client: Client[Any], tool: str, unit_code: str) -> dict[str, Any]:
    result = await client.call_tool(tool, {"unit_code": unit_code})
    assert result.structured_content is not None
    return result.structured_content


async def test_exposes_exactly_three_read_only_tools(client: Client[Any]) -> None:
    tools = {t.name: t for t in await client.list_tools()}
    assert set(tools) == {"get_unit_price", "get_payment_plans", "get_unit_fees"}
    for tool in tools.values():
        assert tool.annotations is not None and tool.annotations.read_only_hint
        assert "customer_id" not in str(tool.input_schema)             # identity never comes from the model


async def test_price_of_an_available_unit(client: Client[Any]) -> None:
    out = await _call(client, "get_unit_price", "A-019")
    assert out["quote"]["status"] == "ok" and out["quote"]["price_egp"] == 9_125_000
    assert out["quote"]["source"]["price_list_version"] == "v2"
    assert "exactly" in out["instruction"]


async def test_conflicting_price_carries_no_number_and_says_so(client: Client[Any]) -> None:
    out = await _call(client, "get_unit_price", "B-405")
    assert out["quote"]["status"] == "conflicting_sources"
    assert out["quote"]["price_egp"] is None
    assert "Do NOT state any number" in out["instruction"] and "price_conflict" in out["instruction"]


async def test_sold_unit(client: Client[Any]) -> None:
    out = await _call(client, "get_unit_price", "E-508")
    assert (out["quote"]["status"], out["quote"]["price_egp"]) == ("unit_unavailable", None)


async def test_unknown_unit_is_a_readable_tool_error(client: Client[Any]) -> None:
    with pytest.raises(ToolError, match="not_found"):
        await client.call_tool("get_unit_price", {"unit_code": "Z-999"})


async def test_malformed_code_is_rejected_before_the_service(client: Client[Any]) -> None:
    with pytest.raises(ToolError):
        await client.call_tool("get_unit_price", {"unit_code": "the cheapest one"})


async def test_payment_plans(client: Client[Any]) -> None:
    out = await _call(client, "get_payment_plans", "A-019")
    plans = {p["plan_code"]: p for p in out["options"]["plans"]}
    assert set(plans) == {"PP-CASH", "PP-R3"}
    assert plans["PP-R3"]["installment_egp"] == 532_292


async def test_fees_for_a_blocked_price_keep_only_fixed_amounts(client: Client[Any]) -> None:
    out = await _call(client, "get_unit_fees", "B-405")
    fees = {f["code"]: f for f in out["breakdown"]["fees"]}
    assert fees["maintenance_deposit"]["amount_egp"] is None
    assert fees["contract_admin"]["amount_egp"] == 5_000
    assert "Fixed-amount fees may still be stated" in out["instruction"]
