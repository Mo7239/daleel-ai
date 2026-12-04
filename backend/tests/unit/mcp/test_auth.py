"""Agent → MCP tokens: minted by the agent runtime, verified by every MCP server."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import jwt
import pytest
from pydantic import SecretStr

from daleel.core.clock import FixedClock
from daleel.core.config import McpSettings
from daleel.mcp_servers.auth import AgentTokenIssuer, AgentTokenVerifier, Caller

SECRET = "x" * 40
SETTINGS = McpSettings(service_secret=SecretStr(SECRET))
CAIRO = ZoneInfo("Africa/Cairo")


def issuer(at: datetime | None = None, settings: McpSettings = SETTINGS) -> AgentTokenIssuer:
    return AgentTokenIssuer(settings, FixedClock(at or datetime.now(UTC), CAIRO))


async def test_valid_token_round_trips_the_caller() -> None:
    caller = Caller(customer_id=uuid.uuid4(), conversation_id=uuid.uuid4())
    access = await AgentTokenVerifier(SETTINGS).verify_token(issuer().issue(caller))
    assert access is not None
    assert access.claims["sub"] == str(caller.customer_id)
    assert access.claims["cid"] == str(caller.conversation_id)
    assert access.scopes == ["agent"]


async def test_token_without_a_customer_is_rejected() -> None:
    """There is no anonymous mode: a token must name a registered customer."""
    now = datetime.now(UTC)
    claims = {"iss": "daleel-agent", "aud": "daleel-mcp", "iat": now, "exp": now + timedelta(minutes=5),
              "sub": "anonymous", "scope": "agent"}
    assert await AgentTokenVerifier(SETTINGS).verify_token(jwt.encode(claims, SECRET)) is None


async def test_expired_token_is_rejected() -> None:
    old = issuer(at=datetime.now(UTC) - timedelta(hours=1)).issue(Caller(uuid.uuid4(), None))
    assert await AgentTokenVerifier(SETTINGS).verify_token(old) is None

async def test_token_signed_with_another_secret_is_rejected() -> None:
    other = McpSettings(service_secret=SecretStr("y" * 40))
    token = issuer(settings=other).issue(Caller(uuid.uuid4(), None))
    assert await AgentTokenVerifier(SETTINGS).verify_token(token) is None


async def test_customer_login_jwt_cannot_be_used_on_mcp() -> None:
    """Even with the SAME secret, a token without our issuer/audience is refused."""
    now = datetime.now(UTC)
    login = jwt.encode({"sub": str(uuid.uuid4()), "iat": now, "exp": now + timedelta(minutes=5)}, SECRET)
    assert await AgentTokenVerifier(SETTINGS).verify_token(login) is None


async def test_garbage_is_rejected() -> None:
    assert await AgentTokenVerifier(SETTINGS).verify_token("not-a-jwt") is None


def test_short_secret_is_refused() -> None:
    with pytest.raises(ValueError, match="32"):
        issuer(settings=McpSettings(service_secret=SecretStr("short")))
