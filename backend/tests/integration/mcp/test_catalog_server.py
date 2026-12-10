"""The catalog MCP server as the agent sees it: closed schemas, the customer from the token, guidance per result —
and the inside of a flat from its plan (batch T1b): its rooms, and the walk between them."""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from sqlalchemy import delete, select, update
from tests.unit.domain.test_tours import FLAT

from daleel.core.clock import FixedClock
from daleel.core.config import CrmSettings
from daleel.db.models import Building, Customer, InteractionEvent, LayoutRoom, Phase, Project, Unit, UnitLayout
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.crm import PreferenceUpdate
from daleel.domain.enums import (
    ActorType,
    FeedbackReason,
    InteractionKind,
    PreferenceField,
    PreferenceStatus,
    UnitFeedback,
)
from daleel.domain.tours import LayoutFile, room_facts
from daleel.mcp_servers.auth import Caller
from daleel.mcp_servers.catalog import build_catalog_server
from daleel.services.catalog import CatalogService
from daleel.services.crm import CrmService
from daleel.services.flat_inside import InsideDesk
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.leads import ProjectDirectory
from daleel.services.listings import ListingService
from daleel.services.pricing import PricingService
from daleel.services.search_trail import SearchTrail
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
    async with Client(build_catalog_server(catalog, ListingService(seeded_db, pricing, catalog), InsideDesk(seeded_db),
                                           caller=lambda: caller)) as c:
        yield c


async def _call(client: Client[Any], tool: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await client.call_tool(tool, args)
    assert result.structured_content is not None
    return result.structured_content


async def test_exposes_seven_read_only_tools(client: Client[Any]) -> None:
    tools = {t.name: t for t in await client.list_tools()}
    assert set(tools) == {"search_units", "search_rentals", "search_lands", "get_unit_details", "compare_units",
                          "get_unit_layout", "get_route_in_unit"}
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


# ------------------------------------------------------------------------------------------------ inside a flat
@pytest.fixture
async def a019_layout(seeded_db: Database) -> AsyncIterator[None]:
    """A-019 shows the test flat's layout (chosen for it); everything goes back afterwards."""
    plan = LayoutFile.model_validate(FLAT)
    async with UnitOfWork(seeded_db) as uow:
        s = uow.session
        unit = await s.scalar(select(Unit).where(Unit.code == "A-019"))
        assert unit is not None
        project = await s.scalar(select(Project.id).join(Phase).join(Building).where(Building.id == unit.building_id))
        layout = UnitLayout(project_id=project, code="T1", name_ar=plan.name_ar, unit_type_code=unit.unit_type_code,
                            bathrooms=2, finishing=unit.finishing, plan=FLAT, plan_svg="<svg/>", plan_origin_x=0,
                            plan_origin_y=0, plan_scale=64, area_m2=72, version=1)
        s.add(layout)
        await s.flush()
        for i, f in enumerate(room_facts(plan, {"reception", "kitchen", "corridor"})):
            s.add(LayoutRoom(layout_id=layout.id, key=f.id, name_ar=f.name_ar, kind=f.kind, area_m2=f.area_m2,
                             outdoor=f.outdoor, windows=f.windows, balcony=f.balcony, joins=f.joins, pano_key=None,
                             camera_x=f.camera[0], camera_y=f.camera[1], walk_to=[], sort_order=i))
        unit.layout_id = layout.id
        await uow.commit()
    yield
    async with UnitOfWork(seeded_db) as uow:
        await uow.session.execute(update(Unit).where(Unit.code == "A-019").values(layout_id=None))
        await uow.session.execute(delete(UnitLayout).where(UnitLayout.code == "T1"))
        await uow.commit()


async def test_the_inside_of_a_flat(client: Client[Any], a019_layout: None) -> None:
    out = await _call(client, "get_unit_layout", {"unit_code": "a-019"})
    inside = out["inside"]
    assert (inside["unit_code"], inside["layout_code"], inside["indoor_area_m2"]) == ("A-019", "T1", 72.0)
    rooms = {r["key"]: r for r in inside["rooms"]}
    assert rooms["reception"]["room_area_m2"] == 30.0 and rooms["reception"]["windows"] == 2
    assert rooms["reception"]["opens_to"] == ["المطبخ", "الطرقة", "البلكونة"]
    assert rooms["corridor"]["flat_door"] and rooms["balcony"]["outdoor"]
    assert "حوالي" in out["instruction"] and "compass" in out["instruction"]


async def test_the_walk_from_the_flats_door_and_from_where_the_customer_looks(client: Client[Any],
                                                                             a019_layout: None) -> None:
    door = (await _call(client, "get_route_in_unit", {"unit_code": "A-019", "to_room": "المطبخ"}))["route"]
    assert door["from_flat_door"] and door["to_ar"] == "المطبخ"
    assert [(leg["head_ar"], leg["walk_m"], leg["door_side_ar"], leg["into_ar"]) for leg in door["legs"]] == [
        ("امشي على طول", 3, "على إيدك اليمين", "الريسبشن"), ("امشي على طول", 4, "على إيدك الشمال", "المطبخ")]
    assert door["total_walk_m"] == 7

    tour = await _call(client, "get_route_in_unit", {"unit_code": "A-019", "to_room": "kitchen",
                                                     "from_room": "reception", "facing": 0.5})
    assert [(leg["head_ar"], leg["door_side_ar"]) for leg in tour["route"]["legs"]] == [("لف يمين", "قدامك")]
    blind = await _call(client, "get_route_in_unit", {"unit_code": "A-019", "to_room": "kitchen",
                                                      "from_room": "reception"})
    assert blind["route"]["legs"][0]["head_ar"] is None and "unknown" in blind["instruction"]
    with pytest.raises(ToolError):
        await client.call_tool("get_route_in_unit", {"unit_code": "A-019", "to_room": "kitchen", "facing": 2})


async def test_no_plan_and_no_such_room_come_back_readable(client: Client[Any], a019_layout: None) -> None:
    with pytest.raises(ToolError, match="مفيش أوضة"):
        await client.call_tool("get_route_in_unit", {"unit_code": "A-019", "to_room": "الجراج"})
    with pytest.raises(ToolError, match="مالهاش مسقط"):
        await client.call_tool("get_unit_layout", {"unit_code": "B-405"})


async def test_a_search_notes_its_market_for_the_recommender(seeded_db: Database, customer: uuid.UUID) -> None:
    """Batch R4: each search tool writes one "search" event (its market) — once per market within half an hour —
    and answers exactly as without it."""
    pricing = PricingService(seeded_db, CLOCK)
    catalog = CatalogService(seeded_db, pricing, ProjectDirectory(seeded_db, "DALEEL"))
    caller = Caller(customer_id=customer, conversation_id=uuid.uuid4())
    server = build_catalog_server(catalog, ListingService(seeded_db, pricing, catalog), InsideDesk(seeded_db),
                                  caller=lambda: caller, trail=SearchTrail(seeded_db, CLOCK))
    async with Client(server) as c:
        plain = await _call(c, "search_units", {"filters": {"unit_types": ["apartment_3br"]}})
        again = await _call(c, "search_units", {"filters": {"unit_types": ["apartment_3br"]}})
        await _call(c, "search_lands", {"filters": {}})
        await _call(c, "search_rentals", {"filters": {}})
    assert plain == again                                                  # the answer is the search's alone
    async with seeded_db.session() as s:
        rows = (await s.execute(select(InteractionEvent.kind, InteractionEvent.unit_id, InteractionEvent.surface,
                                       InteractionEvent.context)
                                .where(InteractionEvent.customer_id == customer))).all()
    assert sorted(r.context["market"] for r in rows) == ["land", "rent", "sale"]     # the two sale searches: one
    assert {(r.kind, r.unit_id, r.surface) for r in rows} == {(InteractionKind.SEARCH, None, "chat")}
    assert {r.context["tool"] for r in rows} == {"search_units", "search_lands", "search_rentals"}

