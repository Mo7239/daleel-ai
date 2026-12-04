"""Input types and annotations shared by every MCP server."""
from __future__ import annotations

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

# A fixed-format identifier, so a pattern check is right here (it validates the MODEL's output, not customer text).
UnitCode = Annotated[str, Field(min_length=3, max_length=10, pattern=r"^\s*[A-Za-z]{1,3}-?\d{3}\s*$",
                                description="Unit code exactly as the customer or a previous tool gave it, e.g. "
                                            "A-019 or RR-001")]

BookingCode = Annotated[str, Field(pattern=r"^\s*[Bb]-[A-Za-z0-9]{6}\s*$",
                                   description="Booking code exactly as a previous tool returned it, e.g. B-4K9Q2M")]

TicketCode = Annotated[str, Field(pattern=r"^\s*[Tt]-[A-Za-z0-9]{6}\s*$",
                                  description="Ticket code exactly as a previous tool returned it, e.g. T-7F3K9Q")]

READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False)
