"""The booking MCP server as the agent sees it. Identity comes from the (here: injected) caller, never from args."""
from __future__ import annotations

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
from daleel.core.config import BookingSettings
from daleel.db.models import Booking, Customer, Project
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.mcp_servers.auth import Caller
from daleel.mcp_servers.booking import build_booking_server
from daleel.services.booking import BookingService
from daleel.services.slots import SlotPlanner

CAIRO = ZoneInfo("Africa/Cairo")
NOW = datetime(2026, 10, 12, 8, 0, tzinfo=CAIRO)
TUE_11 = "2026-10-13T11:00"


@pytest.fixture
async def setup(seeded_db: Database) -> AsyncIterator[tuple[Database, BookingService, list[Caller]]]:
    clock = FixedClock(NOW, CAIRO)
    async with seeded_db.session() as s:
        project_id = await s.scalar(select(Project.id))
    assert project_id is not None
    await SlotPlanner(seeded_db, clock, BookingSettings()).ensure(project_id)
    async with UnitOfWork(seeded_db) as uow:
        people = [Customer(full_name=n, first_name=n, phone_e164=f"+20111111111{i}", email=f"m{i}@example.com",
                           password_hash="x") for i, n in enumerate(["منى", "سامي"])]
        uow.session.add_all(people)
        await uow.commit()
    callers = [Caller(customer_id=p.id, conversation_id=uuid.uuid4()) for p in people]
    yield seeded_db, BookingService(seeded_db, clock, BookingSettings()), callers


def _server(svc: BookingService, caller: Caller) -> FastMCP:
    return build_booking_server(svc, caller=lambda: caller)


async def _call(server: FastMCP, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    async with Client(server) as c:
        result = await c.call_tool(tool, args)
    out: dict[str, Any] | None = result.structured_content
    assert out is not None
    return out


async def _book_code(server: FastMCP, unit: str = "A-019", at: str = TUE_11) -> str:
    out = await _call(server, "book_viewing", {"unit_code": unit, "starts_at": at})
    return str(out["outcome"]["booking"]["code"])


async def test_no_tool_accepts_a_customer_id(setup: tuple[Database, BookingService, list[Caller]]) -> None:
    _, svc, callers = setup
    async with Client(_server(svc, callers[0])) as c:
        tools = {t.name: t for t in await c.list_tools()}
    assert set(tools) == {"list_viewing_slots", "book_viewing", "reschedule_viewing", "cancel_viewing",
                          "get_my_viewings"}
    for tool in tools.values():                                   # identity is never an argument
        assert not any("customer" in name or "lead" in name for name in tool.input_schema.get("properties", {}))
    assert tools["cancel_viewing"].annotations is not None and tools["cancel_viewing"].annotations.destructive_hint


async def test_book_then_retry_creates_one_booking(setup: tuple[Database, BookingService, list[Caller]]) -> None:
    db, svc, callers = setup
    server = _server(svc, callers[0])
    first = await _call(server, "book_viewing", {"unit_code": "A-019", "starts_at": TUE_11})
    again = await _call(server, "book_viewing", {"unit_code": "a-019", "starts_at": TUE_11})   # model retried
    assert first["outcome"]["result"] == "booked" and "booking code" in first["instruction"]
    assert again["outcome"]["replayed"] is True
    assert again["outcome"]["booking"]["code"] == first["outcome"]["booking"]["code"]
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(Booking)) == 1


async def test_unit_taken_offers_alternatives_without_mentioning_others(
        setup: tuple[Database, BookingService, list[Caller]]) -> None:
    _, svc, callers = setup
    await _call(_server(svc, callers[0]), "book_viewing", {"unit_code": "A-019", "starts_at": TUE_11})
    out = await _call(_server(svc, callers[1]), "book_viewing", {"unit_code": "A-019", "starts_at": TUE_11})
    assert out["outcome"]["result"] == "unit_taken" and out["outcome"]["alternatives"]
    assert "Never mention other customers" in out["instruction"]


async def test_each_customer_sees_and_controls_only_their_bookings(
        setup: tuple[Database, BookingService, list[Caller]]) -> None:
    _, svc, callers = setup
    mona, sami = _server(svc, callers[0]), _server(svc, callers[1])
    code = await _book_code(mona)
    assert (await _call(sami, "get_my_viewings", {}))["bookings"] == []
    async with Client(sami) as c:
        with pytest.raises(ToolError, match="not_found"):
            await c.call_tool("cancel_viewing", {"booking_code": code})
    mine = await _call(mona, "get_my_viewings", {})
    assert [b["code"] for b in mine["bookings"]] == [code]


async def test_reschedule_and_cancel(setup: tuple[Database, BookingService, list[Caller]]) -> None:
    _, svc, callers = setup
    server = _server(svc, callers[0])
    code = await _book_code(server)
    moved = await _call(server, "reschedule_viewing", {"booking_code": code, "new_starts_at": "2026-10-13T14:00"})
    new_code = moved["outcome"]["booking"]["code"]
    assert moved["outcome"]["result"] == "booked" and new_code != code
    cancelled = await _call(server, "cancel_viewing", {"booking_code": new_code})
    assert cancelled["booking"]["status"] == "cancelled"
    assert (await _call(server, "get_my_viewings", {}))["bookings"] == []


async def test_slots_list_and_closed_day(setup: tuple[Database, BookingService, list[Caller]]) -> None:
    _, svc, callers = setup
    server = _server(svc, callers[0])
    out = await _call(server, "list_viewing_slots", {"unit_code": "A-019", "from_date": "2026-10-13", "days": 1})
    assert len(out["slots"]) == 8 and out["slots"][0]["starts_at"].startswith("2026-10-13T10:00")
    friday = await _call(server, "book_viewing", {"unit_code": "A-019", "starts_at": "2026-10-16T11:00"})
    assert friday["outcome"]["result"] == "slot_not_offered" and "closed on Fridays" in friday["instruction"]


async def test_malformed_booking_code_is_rejected(setup: tuple[Database, BookingService, list[Caller]]) -> None:
    _, svc, callers = setup
    async with Client(_server(svc, callers[0])) as c:
        with pytest.raises(ToolError):
            await c.call_tool("cancel_viewing", {"booking_code": "my last booking"})
