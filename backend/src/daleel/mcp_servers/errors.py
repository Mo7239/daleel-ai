"""Maps domain errors to MCP tool errors the agent can read — never leaking stack traces or context."""
from __future__ import annotations

import json

import mcp.types as mt
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult

from daleel.core.errors import DaleelError
from daleel.core.logging import get_logger

log = get_logger(__name__)


class DomainErrorMiddleware(Middleware):
    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        try:
            return await call_next(context)
        except DaleelError as exc:
            raise self._public(context.message.name, exc) from exc
        except ToolError as exc:
            # FastMCP wraps whatever the tool raised in a generic ToolError ("Error calling tool ...");
            # if the original was one of OUR domain errors, its code + Arabic message are safe to expose.
            if isinstance(exc.__cause__, DaleelError):
                raise self._public(context.message.name, exc.__cause__) from exc.__cause__
            raise                                      # anything else stays masked (no internals leak)

    @staticmethod
    def _public(tool: str, exc: DaleelError) -> ToolError:
        log.info("mcp_tool_domain_error", tool=tool, code=exc.code, **exc.context)
        return ToolError(json.dumps(exc.to_dict(), ensure_ascii=False))
