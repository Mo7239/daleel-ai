"""The full chain over real HTTP: bearer token → verifier → `current_caller()` inside a tool."""
from __future__ import annotations

import asyncio
import socket
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
import uvicorn
from fastmcp import Client, FastMCP
from pydantic import SecretStr

from daleel.core.clock import FixedClock
from daleel.core.config import McpSettings
from daleel.mcp_servers.auth import AgentTokenIssuer, AgentTokenVerifier, Caller, current_caller

SETTINGS = McpSettings(service_secret=SecretStr("z" * 40))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
async def url() -> AsyncIterator[str]:
    mcp = FastMCP("whoami", auth=AgentTokenVerifier(SETTINGS))

    @mcp.tool
    def whoami() -> dict[str, str]:
        return {"customer_id": str(current_caller().customer_id)}

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(mcp.http_app(), host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    for _ in range(100):                                       # wait (max 5 s) until it accepts connections
        if server.started:
            break
        await asyncio.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True                                  # graceful shutdown (no cancelled-task noise)
    await task


_INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
_HEADERS = {"Accept": "application/json, text/event-stream"}


async def test_tool_sees_the_customer_from_the_token(url: str) -> None:
    customer = uuid.uuid4()
    token = AgentTokenIssuer(SETTINGS, FixedClock(datetime.now(UTC), ZoneInfo("Africa/Cairo"))).issue(
        Caller(customer_id=customer, conversation_id=None))
    async with Client(url, auth=token) as client:
        result = await client.call_tool("whoami", {})
    assert result.structured_content == {"customer_id": str(customer)}


@pytest.mark.parametrize("authorization", [None, "Bearer forged.token.value"])
async def test_request_without_a_valid_token_gets_401(url: str, authorization: str | None) -> None:
    headers = _HEADERS | ({"Authorization": authorization} if authorization else {})
    async with httpx.AsyncClient() as http:
        response = await http.post(url, json=_INIT, headers=headers)
    assert response.status_code == 401
