"""The agent's hands: the 22 MCP tools as LangChain tools, called with the signed token of the current turn.

Why our own adapter instead of `langchain-mcp-adapters`: that package pins `mcp<2`, while our FastMCP 4 servers need
`mcp>=2.3` — installing it silently downgrades the SDK under the servers. We also need more than an adapter:
  * a CLOSED tool list: the servers must expose exactly `EXPECTED_TOOLS`, anything else stops startup;
  * no identity arguments: a schema mentioning customer_id / conversation_id / lead_id is refused
    (identity comes from the token, never from the model);
  * a trace of every call (arguments, result, ok, duration): the evidence for ToolCall rows and the number check;
  * errors come back as results the model can read ({"ok": false, ...}), so one failed call never kills the turn.

Schemas are listed ONCE per process (they don't change while the servers run). Every call opens its own short
connection with the token of the turn it belongs to, so two customers' turns can never share a connection or an
identity, and parallel tool calls never share connection state across tasks.
"""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from fastmcp import Client, FastMCP
from langchain_core.tools import BaseTool, StructuredTool

from daleel.core.config import McpServer, McpSettings
from daleel.core.errors import ConfigurationError, DependencyUnavailable
from daleel.core.logging import get_logger

log = get_logger(__name__)

EXPECTED_TOOLS: Mapping[McpServer, frozenset[str]] = {
    McpServer.PRICING: frozenset({"get_unit_price", "get_payment_plans", "get_unit_fees"}),
    McpServer.CATALOG: frozenset({"search_units", "search_rentals", "search_lands", "get_unit_details",
                                  "compare_units", "get_unit_layout", "get_route_in_unit"}),
    McpServer.BOOKING: frozenset({"list_viewing_slots", "book_viewing", "reschedule_viewing", "cancel_viewing",
                                  "get_my_viewings"}),
    McpServer.CRM: frozenset({"get_customer_profile", "save_preferences", "record_unit_feedback", "request_handoff",
                              "cancel_ticket", "opt_out"}),
    McpServer.KNOWLEDGE: frozenset({"search_knowledge"}),
}

FORBIDDEN_ARGUMENTS = frozenset({"customer_id", "conversation_id", "lead_id"})

Target = str | FastMCP          # URL of a running server, or an in-process server (unit tests)

_DETAIL_CHARS = 500             # how much of a non-domain error the model sees (e.g. which argument was invalid)


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """One MCP tool exactly as its server listed it — the input for building the LangChain tool."""
    server: McpServer
    name: str                                   # "search_units"
    description: str                            # the tool docstring: what the model reads to pick a tool
    input_schema: dict[str, Any]                # JSON schema, forwarded to the model untouched


@dataclass(frozen=True, slots=True)
class ToolCallRecord:
    """One call the agent made in a turn — becomes a ToolCall row; the evidence behind every number it says."""
    server: McpServer
    tool: str
    arguments: dict[str, Any]                   # exactly what the model sent
    result: dict[str, Any]                      # structured result, or {"ok": false, "error": ..., "message_ar": ...}
    ok: bool
    duration_ms: int


@dataclass(slots=True)
class TurnTools:
    """The tools of ONE turn, bound to its token. `calls` fills up, in order, as the agent uses them."""
    tools: list[BaseTool]
    calls: list[ToolCallRecord] = field(default_factory=list)

    def get(self, name: str) -> BaseTool | None:
        return next((t for t in self.tools if t.name == name), None)

    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """A call made by OUR code (not the model), e.g. loading the profile. Same token, same trace."""
        tool = self.get(name)
        if tool is None:
            raise ConfigurationError(reason="unknown tool", tool=name)
        return dict(json.loads(await tool.ainvoke(arguments)))


class McpToolkit:
    """Process-wide: knows the servers and their (validated) tool schemas; hands each turn its own tools."""

    def __init__(self, targets: Mapping[McpServer, Target], *, timeout_s: float,
                 expected: Mapping[McpServer, frozenset[str]] = EXPECTED_TOOLS) -> None:
        if set(targets) != set(expected):
            raise ConfigurationError(reason="mcp targets do not match the expected servers",
                                     targets=sorted(targets), expected=sorted(expected))
        self._targets = dict(targets)
        self._expected = dict(expected)
        self._timeout_s = timeout_s
        self._specs: tuple[ToolSpec, ...] | None = None
        self._lock = asyncio.Lock()

    @classmethod
    def from_settings(cls, settings: McpSettings) -> McpToolkit:
        return cls({server: settings.url(server) for server in McpServer}, timeout_s=settings.call_timeout_s)

    async def specs(self, token: str) -> tuple[ToolSpec, ...]:
        """The validated schemas — listed on first use (with that turn's token), then reused.

        A failed listing is not cached, so the next turn tries again (e.g. after a server restart)."""
        if self._specs is None:
            async with self._lock:
                if self._specs is None:
                    self._specs = await self._load(token)
        return self._specs

    async def for_turn(self, token: str) -> TurnTools:
        """Fresh tools for one turn: every call they make carries `token` and is recorded in `.calls`."""
        specs = await self.specs(token)
        turn = TurnTools(tools=[])
        turn.tools.extend(self._as_tool(spec, token, turn) for spec in specs)
        return turn

    # ------------------------------------------------------------------ listing
    async def _load(self, token: str) -> tuple[ToolSpec, ...]:
        specs: list[ToolSpec] = []
        for server in (s for s in McpServer if s in self._targets):        # stable order: pricing, catalog, ...
            try:
                async with self._client(server, token) as client:
                    listed = await client.list_tools()
            except Exception as exc:              # refused, 401, timeout: nothing to bind the model to
                raise DependencyUnavailable(reason="could not list mcp tools", server=server.value,
                                            error=type(exc).__name__) from exc
            specs.extend(self._validated(server, [
                ToolSpec(server=server, name=t.name, description=(t.description or "").strip(),
                         input_schema=dict(t.input_schema)) for t in listed]))
        log.info("mcp_tools_loaded", count=len(specs))
        return tuple(specs)

    def _validated(self, server: McpServer, specs: list[ToolSpec]) -> list[ToolSpec]:
        names = {s.name for s in specs}
        expected = self._expected[server]
        if names != expected:
            raise ConfigurationError(reason="mcp server exposes unexpected tools", server=server.value,
                                     unexpected=sorted(names - expected), missing=sorted(expected - names))
        for spec in specs:
            leaked = _property_names(spec.input_schema) & FORBIDDEN_ARGUMENTS
            if leaked:
                raise ConfigurationError(reason="tool schema exposes an identity argument", tool=spec.name,
                                         arguments=sorted(leaked))
        return sorted(specs, key=lambda s: s.name)

    # ------------------------------------------------------------------ calling
    def _as_tool(self, spec: ToolSpec, token: str, turn: TurnTools) -> BaseTool:
        async def call(**arguments: Any) -> str:
            record = await self._call(spec, token, arguments)
            turn.calls.append(record)
            return json.dumps(record.result, ensure_ascii=False)

        return StructuredTool(name=spec.name, description=spec.description, args_schema=spec.input_schema,
                              coroutine=call)

    async def _call(self, spec: ToolSpec, token: str, arguments: dict[str, Any]) -> ToolCallRecord:
        started = time.perf_counter()
        try:
            async with asyncio.timeout(self._timeout_s), self._client(spec.server, token) as client:
                response = await client.call_tool(spec.name, arguments, raise_on_error=False)
        except Exception as exc:                  # down, 401 (bad/expired token), timeout: the model is told
            log.error("mcp_call_failed", server=spec.server.value, tool=spec.name, error=type(exc).__name__)
            result, ok = DependencyUnavailable().to_dict(), False
        else:
            ok = not response.is_error
            result = (response.structured_content or {"ok": True}) if ok else _error_result(response.content)
        duration_ms = round((time.perf_counter() - started) * 1000)
        log.info("mcp_tool_called", server=spec.server.value, tool=spec.name, ok=ok, duration_ms=duration_ms)
        return ToolCallRecord(server=spec.server, tool=spec.name, arguments=arguments, result=result, ok=ok,
                              duration_ms=duration_ms)

    def _client(self, server: McpServer, token: str) -> Client[Any]:
        target = self._targets[server]
        if isinstance(target, str):
            return Client(target, auth=token, timeout=self._timeout_s)
        return Client(target, timeout=self._timeout_s)      # in-process: no HTTP, so no bearer header


def _error_result(content: list[Any]) -> dict[str, Any]:
    """A failed call as the model should see it.

    Our domain errors already arrive as public JSON ({"ok": false, "error": "not_found", "message_ar": ...}).
    Anything else (e.g. the model sent an invalid argument) keeps a short detail, so the model can fix its call."""
    text = " ".join(t for block in content if isinstance(t := getattr(block, "text", None), str)).strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict) and "error" in parsed:
        return parsed
    return {"ok": False, "error": "tool_error", "detail": text[:_DETAIL_CHARS]}


def _property_names(schema: Any) -> set[str]:
    """Every property name anywhere in a JSON schema (nested models and $defs included)."""
    names: set[str] = set()
    if isinstance(schema, dict):
        props = schema.get("properties")
        if isinstance(props, dict):
            names |= set(props)
        for value in schema.values():
            names |= _property_names(value)
    elif isinstance(schema, list):
        for value in schema:
            names |= _property_names(value)
    return names
