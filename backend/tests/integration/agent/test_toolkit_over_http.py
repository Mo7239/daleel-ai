"""The 5 real MCP servers over HTTP, exactly as production wires them, seen through the agent's toolkit.

Proves: exactly the 20 approved tools, no identity in any schema, and every call acts for the customer named in
THAT turn's token — the same toolkit serving two customers never mixes them up, and a bad token gets nothing.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from daleel.agent.mcp_tools import EXPECTED_TOOLS, FORBIDDEN_ARGUMENTS, McpToolkit, _property_names
from daleel.core.config import McpServer
from daleel.core.errors import DependencyUnavailable
from daleel.db.session import Database
from tests.integration.agent.support import make_customer, token_for


async def test_exactly_the_20_approved_tools_and_none_takes_an_identity(urls: dict[McpServer, str],
                                                                         seeded_db: Database) -> None:
    turn = await McpToolkit(urls, timeout_s=10).for_turn(token_for(await make_customer(seeded_db, "سلمى", 1)))
    names = [t.name for t in turn.tools]
    assert len(names) == 20 and set(names) == set().union(*EXPECTED_TOOLS.values())
    for tool in turn.tools:
        assert not (_property_names(tool.args_schema) & FORBIDDEN_ARGUMENTS), tool.name


async def test_each_turn_acts_for_the_customer_in_its_own_token(urls: dict[McpServer, str],
                                                                seeded_db: Database) -> None:
    toolkit = McpToolkit(urls, timeout_s=10)                   # ONE toolkit (one process) serving two customers
    salma, omar = await make_customer(seeded_db, "سلمى", 1), await make_customer(seeded_db, "عمر", 2)
    for customer, first_name in [(salma, "سلمى"), (omar, "عمر"), (salma, "سلمى")]:
        turn = await toolkit.for_turn(token_for(customer))
        tool = next(t for t in turn.tools if t.name == "get_customer_profile")
        profile = json.loads(await tool.ainvoke({}))["profile"]
        assert profile["first_name"] == first_name
        assert "phone" not in json.dumps(profile) and "@" not in json.dumps(profile)


async def test_a_real_catalog_call_is_traced_with_its_result(urls: dict[McpServer, str],
                                                             seeded_db: Database) -> None:
    turn = await McpToolkit(urls, timeout_s=10).for_turn(token_for(await make_customer(seeded_db, "سلمى", 1)))
    tool = next(t for t in turn.tools if t.name == "get_unit_details")
    out = json.loads(await tool.ainvoke({"unit_code": "A-019"}))
    assert out["unit"]["unit_code"] == "A-019" and out["unit"]["price_egp"] == 9_125_000
    [call] = turn.calls
    assert (call.server, call.ok, call.result["unit"]["price_egp"]) == (McpServer.CATALOG, True, 9_125_000)


async def test_a_forged_token_cannot_even_list_the_tools(urls: dict[McpServer, str]) -> None:
    with pytest.raises(DependencyUnavailable):
        await McpToolkit(urls, timeout_s=10).for_turn("forged.token.value")


async def test_an_expired_token_gets_no_data_even_with_cached_schemas(urls: dict[McpServer, str],
                                                                      seeded_db: Database) -> None:
    salma = await make_customer(seeded_db, "سلمى", 1)
    toolkit = McpToolkit(urls, timeout_s=10)
    await toolkit.specs(token_for(salma))                      # schemas cached by a valid turn
    stale = token_for(salma, at=datetime.now(UTC) - timedelta(hours=1))
    turn = await toolkit.for_turn(stale)
    tool = next(t for t in turn.tools if t.name == "get_customer_profile")
    out = json.loads(await tool.ainvoke({}))
    assert out["ok"] is False and "profile" not in out
    assert turn.calls[0].ok is False
