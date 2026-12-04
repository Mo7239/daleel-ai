"""Agent → MCP authentication.

The agent runtime mints a short-lived token per turn (`AgentTokenIssuer`) carrying WHO the turn is for
(customer + conversation). Every MCP server verifies it (`AgentTokenVerifier`). Tools read the caller with
`current_caller()` — so `customer_id` is never a tool argument and the LLM cannot choose or forge it.

A separate secret from the customer-facing JWT: a customer's login token can never call an MCP server.
Every caller is a customer row — the app has no anonymous mode, so a token without one is refused. A visitor's
one message before signing up runs as a GUEST customer (`guest` claim): the tools that act in the real world
(bookings, tickets, opt-out) refuse guests with `account_required` (see `members_only`).
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

import jwt
from fastmcp.server.auth import AccessToken, TokenVerifier
from fastmcp.server.dependencies import get_access_token

from daleel.core.clock import Clock
from daleel.core.config import McpSettings
from daleel.core.errors import Forbidden, Unauthorized
from daleel.core.logging import get_logger

log = get_logger(__name__)

_ALGORITHM = "HS256"
_ISSUER = "daleel-agent"
SCOPE_AGENT = "agent"


@dataclass(frozen=True, slots=True)
class Caller:
    customer_id: uuid.UUID                 # always a registered customer
    conversation_id: uuid.UUID | None      # None when the call doesn't come from a chat (e.g. a background job)
    is_guest: bool = False                 # a visitor who hasn't signed up yet (one message only)


CallerProvider = Callable[[], Caller]           # injected into servers (tests pass a fixed caller)


class AgentTokenIssuer:
    def __init__(self, settings: McpSettings, clock: Clock) -> None:
        self._secret = settings.service_secret.get_secret_value()
        self._ttl = timedelta(seconds=settings.token_ttl_s)
        self._audience = settings.audience
        self._clock = clock
        if len(self._secret) < 32:
            raise ValueError("MCP__SERVICE_SECRET must be at least 32 characters")

    def issue(self, caller: Caller) -> str:
        now = self._clock.now_utc()
        claims = {
            "iss": _ISSUER, "aud": self._audience, "iat": now, "exp": now + self._ttl,
            "sub": str(caller.customer_id),
            "cid": str(caller.conversation_id) if caller.conversation_id else None,
            "scope": SCOPE_AGENT,
            "guest": caller.is_guest,
        }
        return jwt.encode(claims, self._secret, algorithm=_ALGORITHM)


class AgentTokenVerifier(TokenVerifier):
    def __init__(self, settings: McpSettings) -> None:
        super().__init__(required_scopes=[SCOPE_AGENT])
        self._secret = settings.service_secret.get_secret_value()
        self._audience = settings.audience

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            claims = jwt.decode(token, self._secret, algorithms=[_ALGORITHM], audience=self._audience,
                                issuer=_ISSUER, options={"require": ["exp", "iat", "sub", "aud", "iss"]})
            uuid.UUID(claims["sub"])                       # must name a real customer id
        except (jwt.PyJWTError, ValueError) as exc:
            log.warning("mcp_token_rejected", reason=type(exc).__name__)
            return None
        return AccessToken(token=token, client_id=_ISSUER, scopes=str(claims.get("scope", "")).split(),
                           expires_at=int(claims["exp"]), subject=claims["sub"], claims=claims)


def current_caller() -> Caller:
    """Who this tool call is for. Raises if the request carried no verified token."""
    token = get_access_token()
    if token is None:
        raise Unauthorized(reason="no verified agent token on this MCP request")
    cid = token.claims.get("cid")
    return Caller(customer_id=uuid.UUID(str(token.claims["sub"])),
                  conversation_id=uuid.UUID(str(cid)) if cid else None,
                  is_guest=token.claims.get("guest") is True)


class AccountRequired(Forbidden):
    """A guest asked for something only an account can do. The agent reads the message and tells the visitor."""
    code = "account_required"
    default_message_ar = ("الخطوة دي محتاجة حساب مجاني. الزائر يقدر يعمل حساب من الزرار اللي تحت الرسالة، "
                          "والمحادثة دي هتفضل معاه.")


def members_only(caller: Caller) -> Caller:
    """Input: the tool's caller. Output: the same caller — or AccountRequired for a guest."""
    if caller.is_guest:
        raise AccountRequired(reason="guest caller")
    return caller
