"""The CRM MCP server as the agent sees it: privacy, closed schemas, handoffs (open / cancel) and opt-out."""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from daleel.core.clock import FixedClock
from daleel.core.config import CrmSettings
from daleel.db.models import Customer
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.mcp_servers.auth import Caller
from daleel.mcp_servers.crm import build_crm_server
from daleel.services.crm import CrmService
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.leads import ProjectDirectory
from daleel.services.tickets import TicketDesk

CAIRO = ZoneInfo("Africa/Cairo")
NOW = datetime(2026, 10, 12, 8, 0, tzinfo=CAIRO)
PHONE, EMAIL = "+201055544433", "salma@example.com"


@pytest.fixture
async def server(seeded_db: Database) -> AsyncIterator[FastMCP]:
    clock = FixedClock(NOW, CAIRO)
    desk = TicketDesk(clock, CrmSettings())
    crm = CrmService(seeded_db, clock, ProjectDirectory(seeded_db, "DALEEL"), desk,
                     HotLeadEvaluator(seeded_db, clock, CrmSettings(), desk))
    async with UnitOfWork(seeded_db) as uow:
        c = Customer(full_name="سلمى أحمد", first_name="سلمى", phone_e164=PHONE, email=EMAIL, password_hash="x")
        uow.session.add(c)
        await uow.commit()
    caller = Caller(customer_id=c.id, conversation_id=uuid.uuid4())
    yield build_crm_server(crm, caller=lambda: caller)


async def _call(server: FastMCP, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    async with Client(server) as c:
        result = await c.call_tool(tool, args)
    out: dict[str, Any] | None = result.structured_content
    assert out is not None
    return out


async def test_tools_and_closed_schemas(server: FastMCP) -> None:
    async with Client(server) as c:
        tools = {t.name: t for t in await c.list_tools()}
    assert set(tools) == {"get_customer_profile", "save_preferences", "record_unit_feedback", "request_handoff",
                          "cancel_ticket", "opt_out"}
    for tool in tools.values():
        assert not any("customer" in name for name in tool.input_schema.get("properties", {}))
    reasons = tools["request_handoff"].input_schema["properties"]["reason"]["enum"]
    assert "complaint" in reasons and "hot_lead" not in reasons                   # the system decides hot leads


async def test_profile_never_leaks_contact_data(server: FastMCP) -> None:
    out = await _call(server, "get_customer_profile", {})
    assert out["profile"]["first_name"] == "سلمى"
    assert PHONE not in str(out) and EMAIL not in str(out) and "أحمد" not in str(out)
    assert "budget_total" in out["instruction"]                                   # still worth asking


async def test_save_preferences_validates_shapes(server: FastMCP) -> None:
    ok = await _call(server, "save_preferences", {"updates": [
        {"field": "budget_total", "status": "stated", "value": 8500000, "value_text_ar": "حوالي 8.5 مليون"},
        {"field": "view", "status": "dont_care"}]})
    assert {p["field"] for p in ok["result"]["saved"]} == {"budget_total", "view"}
    async with Client(server) as c:
        with pytest.raises(ToolError):
            await c.call_tool("save_preferences", {"updates": [
                {"field": "budget_total", "status": "stated", "value": "cheap"}]})
        with pytest.raises(ToolError):
            await c.call_tool("save_preferences", {"updates": [{"field": "pets", "status": "stated", "value": "cat"}]})


async def test_handoff_gives_a_ticket_and_is_not_duplicated(server: FastMCP) -> None:
    args = {"reason": "human_requested", "summary_ar": "العميلة عاوزة تكلم مندوب عن الوحدة A-019"}
    first = await _call(server, "request_handoff", args)
    again = await _call(server, "request_handoff", args)
    code = first["outcome"]["ticket"]["code"]
    assert code.startswith("T-") and code in first["instruction"]
    assert again["outcome"]["already_open"] is True and again["outcome"]["ticket"]["code"] == code
    async with Client(server) as c:
        with pytest.raises(ToolError):
            await c.call_tool("request_handoff", {"reason": "hot_lead", "summary_ar": "عميل ساخن جدا جدا"})


async def test_cancel_ticket_cancels_only_an_existing_ticket_code(server: FastMCP) -> None:
    opened = await _call(server, "request_handoff", {"reason": "discount_request",
                                                     "summary_ar": "العميلة طالبة خصم على الوحدة A-019"})
    code = opened["outcome"]["ticket"]["code"]
    out = await _call(server, "cancel_ticket", {"ticket_code": code})
    assert out["ticket"]["status"] == "cancelled" and code in out["instruction"]
    async with Client(server) as c:
        with pytest.raises(ToolError, match="not_found"):
            await c.call_tool("cancel_ticket", {"ticket_code": "T-ZZZZZZ"})
        with pytest.raises(ToolError):
            await c.call_tool("cancel_ticket", {"ticket_code": "B-4K9Q2M"})      # a booking code is not a ticket


async def test_unit_feedback_and_opt_out(server: FastMCP) -> None:
    fb = await _call(server, "record_unit_feedback", {"unit_code": "A-019", "feedback": "rejected", "reason": "price"})
    assert "Do not offer this unit again" in fb["instruction"]
    out = await _call(server, "opt_out", {"channel": "all"})
    assert out["consent"]["marketing_whatsapp"] is False and out["consent"]["marketing_email"] is False
    assert "account settings" in out["instruction"]


async def test_a_data_deletion_request_goes_to_the_specialised_department(server: FastMCP) -> None:
    out = await _call(server, "request_handoff", {"reason": "data_deletion",
                                                  "summary_ar": "العميلة عاوزة تمسح بياناتها وحسابها"})
    note = out["instruction"]
    assert "القسم المختص" in note and "within 30 days" in note and "sales rep will contact" not in note
