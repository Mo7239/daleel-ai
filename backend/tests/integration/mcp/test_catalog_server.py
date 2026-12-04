"""The catalog MCP server as the agent sees it: closed schemas, the customer from the token, guidance per result."""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from daleel.core.clock import FixedClock
from daleel.core.config import CrmSettings
from daleel.db.models import Customer
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.crm import PreferenceUpdate
from daleel.domain.enums import ActorType, FeedbackReason, PreferenceField, PreferenceStatus, UnitFeedback
from daleel.mcp_servers.auth import Caller
from daleel.mcp_servers.catalog import build_catalog_server
from daleel.services.catalog import CatalogService
from daleel.services.crm import CrmService
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.leads import ProjectDirectory
from daleel.services.listings import ListingService
from daleel.services.pricing import PricingService
from daleel.services.tickets import TicketDesk

CAIRO = ZoneInfo("Africa/Cairo")
CLOCK = FixedClock(datetime(2026, 10, 12, 12, 0, tzinfo=CAIRO), CAIRO)


@pytest.fixture
async def customer(seeded_db: Database) -> uuid.UUID:
    async with UnitOfWork(seeded_db) as uow:
        c = Customer(full_name="سلمى أحمد", first_name="سلمى", phone_e164="+201055544433", email="s@example.com",
                     password_hash="x")
        uow.session.add(c)
        await uow.commit()
        return c.id


@pytest.fixture
def crm(seeded_db: Database) -> CrmService:
    desk = TicketDesk(CLOCK, CrmSettings())
    return CrmService(seeded_db, CLOCK, ProjectDirectory(seeded_db, "DALEEL"), desk,
                      HotLeadEvaluator(seeded_db, CLOCK, CrmSettings(), desk))


@pytest.fixture
async def client(seeded_db: Database, customer: uuid.UUID) -> AsyncIterator[Client[Any]]:
    pricing = PricingService(seeded_db, CLOCK)
    catalog = CatalogService(seeded_db, pricing, ProjectDirectory(seeded_db, "DALEEL"))
    caller = Caller(customer_id=customer, conversation_id=uuid.uuid4())
    async with Client(build_catalog_server(catalog, ListingService(seeded_db, pricing, catalog),
                                           caller=lambda: caller)) as c:
        yield c


async def _call(client: Client[Any], tool: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await client.call_tool(tool, args)
    assert result.structured_content is not None
    return result.structured_content


async def test_exposes_five_read_only_tools(client: Client[Any]) -> None:
    tools = {t.name: t for t in await client.list_tools()}
    assert set(tools) == {"search_units", "search_rentals", "search_lands", "get_unit_details", "compare_units"}
    assert all(t.annotations is not None and t.annotations.read_only_hint for t in tools.values())


async def test_search_schema_is_closed_and_typed(client: Client[Any]) -> None:
    """The model can only send known filters with known values (enums), nothing free-form — and no card count."""
    tool = next(t for t in await client.list_tools() if t.name == "search_units")
    schema = str(tool.input_schema)
    assert "apartment_3br" in schema and "best_match" in schema
    filters = set(tool.input_schema["properties"]["filters"]["properties"])
    assert "exclude_codes" in filters
    assert not filters & {"limit", "project", "project_codes", "customer_id"}
    with pytest.raises(ToolError):
        await client.call_tool("search_units", {"filters": {"mood": "something nice"}})
    with pytest.raises(ToolError):
        await client.call_tool("search_units", {"filters": {"unit_types": ["villa"]}})


async def test_search_returns_grouped_units_and_guidance(client: Client[Any]) -> None:
    out = await _call(client, "search_units", {"filters": {"unit_types": ["apartment_3br"], "phases": ["P1"]}})
    [group] = out["result"]["groups"]
    assert (group["project_code"], group["total_matches"]) == ("DALEEL", 11)
    assert [u["unit_code"] for u in group["units"]] == ["B-418", "A-116", "A-131"]
    assert all(u["matched"] == [] and u["previously_shown"] is False for u in group["units"])
    assert "8 more match in DALEEL" in out["instruction"] and "exclude_codes" in out["instruction"]


async def test_the_customer_comes_from_the_token(client: Client[Any], crm: CrmService, customer: uuid.UUID) -> None:
    """Rejections and the project choice saved for the token's customer shape the result; the model sent neither."""
    await crm.record_unit_feedback(customer, "B-418", UnitFeedback.REJECTED, FeedbackReason.PRICE,
                                   actor=ActorType.AGENT)
    await crm.save_preferences(customer, [PreferenceUpdate(field=PreferenceField.PROJECT,
                                                           status=PreferenceStatus.STATED, value="DALEEL")],
                               actor=ActorType.AGENT)
    out = await _call(client, "search_units", {"filters": {"unit_types": ["apartment_3br"], "phases": ["P1"]}})
    assert "B-418" not in [u["unit_code"] for u in out["result"]["groups"][0]["units"]]
    assert out["result"]["excluded_rejected"] == 1 and out["result"]["project_scope"] == "DALEEL"
    assert "never offer them again" in out["instruction"]
    assert "never suggest another project" in out["instruction"] and "dont_care" in out["instruction"]


async def test_empty_search_tells_the_agent_not_to_invent(client: Client[Any]) -> None:
    out = await _call(client, "search_units", {"filters": {"unit_types": ["townhouse"], "ready_now": True}})
    assert out["result"]["groups"] == [] and out["result"]["alternatives"] == []
    assert "Do NOT invent units" in out["instruction"]


async def test_over_budget_alternatives_come_with_how_much_more(client: Client[Any]) -> None:
    out = await _call(client, "search_units", {"filters": {"budget_max_egp": 3_900_000}})
    alternatives = out["result"]["alternatives"]
    assert out["result"]["total_matches"] == 0 and alternatives
    assert all(0 < a["over_budget_egp"] <= 390_000 for a in alternatives)
    assert "over_budget_egp" in out["instruction"] and "Do NOT invent units" in out["instruction"]


async def test_details_of_sold_unit_say_not_available(client: Client[Any]) -> None:
    out = await _call(client, "get_unit_details", {"unit_code": "E-508"})
    assert out["unit"]["status"] == "sold" and out["unit"]["price_egp"] is None
    assert "NOT available" in out["instruction"]


async def test_compare(client: Client[Any]) -> None:
    out = await _call(client, "compare_units", {"unit_codes": ["A-019", "B-405"]})
    assert [u["price_egp"] for u in out["units"]] == [9_125_000, None]


async def test_compare_rejects_a_single_unit(client: Client[Any]) -> None:
    with pytest.raises(ToolError):
        await client.call_tool("compare_units", {"unit_codes": ["A-019"]})
