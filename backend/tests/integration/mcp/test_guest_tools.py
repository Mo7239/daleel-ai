"""A guest (a visitor's one message before signing up) through the MCP tools: everything that reads or learns works,
everything that acts in the real world (bookings, tickets, opt-out) answers `account_required`."""
from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError
from sqlalchemy import func, select

from daleel.core.clock import FixedClock
from daleel.core.config import BookingSettings, CrmSettings
from daleel.db.models import Customer, HandoffTicket, Project
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.mcp_servers.auth import Caller
from daleel.mcp_servers.booking import build_booking_server
from daleel.mcp_servers.crm import build_crm_server
from daleel.services.booking import BookingService
from daleel.services.crm import CrmService
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.leads import ProjectDirectory
from daleel.services.slots import SlotPlanner
from daleel.services.tickets import TicketDesk

CAIRO = ZoneInfo("Africa/Cairo")
NOW = datetime(2026, 10, 12, 8, 0, tzinfo=CAIRO)


@pytest.fixture
async def servers(seeded_db: Database) -> AsyncIterator[tuple[FastMCP, FastMCP]]:
    clock = FixedClock(NOW, CAIRO)
    desk = TicketDesk(clock, CrmSettings())
    crm = CrmService(seeded_db, clock, ProjectDirectory(seeded_db, "DALEEL"), desk,
                     HotLeadEvaluator(seeded_db, clock, CrmSettings(), desk))
    async with seeded_db.session() as s:
        project_id = await s.scalar(select(Project.id))
    assert project_id is not None
    await SlotPlanner(seeded_db, clock, BookingSettings()).ensure(project_id)
    async with UnitOfWork(seeded_db) as uow:
        guest = Customer(full_name="", first_name="", password_hash="!guest", is_guest=True, guest_key_hash="a" * 64)
        uow.session.add(guest)
        await uow.commit()
    caller = Caller(customer_id=guest.id, conversation_id=uuid.uuid4(), is_guest=True)
    yield (build_crm_server(crm, caller=lambda: caller),
           build_booking_server(BookingService(seeded_db, clock, BookingSettings()), caller=lambda: caller))


async def _call(server: FastMCP, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    async with Client(server) as c:
        result = await c.call_tool(tool, args)
    out: dict[str, Any] | None = result.structured_content
    assert out is not None
    return out


async def _refused(server: FastMCP, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    async with Client(server) as c:
        with pytest.raises(ToolError) as caught:
            await c.call_tool(tool, args)
    error: dict[str, Any] = json.loads(str(caught.value))
    return error


async def test_a_guest_reads_and_is_remembered(servers: tuple[FastMCP, FastMCP], seeded_db: Database) -> None:
    crm, booking = servers
    profile = await _call(crm, "get_customer_profile", {})
    assert profile["profile"]["is_guest"] is True and profile["profile"]["first_name"] == ""
    assert profile["instruction"].startswith("This visitor has not signed up yet")
    assert (await _call(booking, "list_viewing_slots", {"unit_code": "A-019"}))["slots"]

    saved = await _call(crm, "save_preferences", {"updates": [          # 3 hot-lead signals at once
        {"field": "budget_total", "status": "stated", "value": 8500000},
        {"field": "purchase_timeline", "status": "stated", "value": 1}]})
    assert saved["result"]["hot_lead"]["is_hot"] is True
    assert saved["result"]["hot_lead"]["ticket"] is None                  # no contact to call: waits for sign-up
    async with seeded_db.session() as s:
        assert await s.scalar(select(func.count()).select_from(HandoffTicket)) == 0


async def test_acting_in_the_real_world_needs_an_account(servers: tuple[FastMCP, FastMCP]) -> None:
    crm, booking = servers
    for server, tool, args in (
            (booking, "book_viewing", {"unit_code": "A-019", "starts_at": "2026-10-13T11:00"}),
            (booking, "reschedule_viewing", {"booking_code": "B-4K9Q2M", "new_starts_at": "2026-10-13T11:00"}),
            (booking, "cancel_viewing", {"booking_code": "B-4K9Q2M"}),
            (crm, "request_handoff", {"reason": "human_requested", "summary_ar": "عايز يكلم حد من المبيعات"}),
            (crm, "cancel_ticket", {"ticket_code": "T-7F3K9Q"}),
            (crm, "opt_out", {"channel": "all"})):
        error = await _refused(server, tool, args)
        assert error["error"] == "account_required", tool
        assert "حساب مجاني" in error["message_ar"]
