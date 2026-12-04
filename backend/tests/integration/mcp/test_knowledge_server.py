"""The knowledge MCP server as the agent sees it: the question, the units (or project) it is about, and one answer
per project with what to do with it."""
from __future__ import annotations

import shutil
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from qdrant_client import QdrantClient
from tests.integration.knowledge_setup import index, ingest_docs, scoped

from daleel.db.models import Customer
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.mcp_servers.auth import Caller
from daleel.mcp_servers.knowledge import build_knowledge_server

pytestmark = pytest.mark.skipif(shutil.which("pdftohtml") is None, reason="poppler not installed")


@pytest.fixture
def qdrant() -> Iterator[QdrantClient]:
    client = QdrantClient(location=":memory:")
    yield client
    client.close()


@pytest.fixture
async def client(seeded_db: Database, tmp_path: Path, qdrant: QdrantClient) -> AsyncIterator[Client[Any]]:
    idx = index(qdrant)
    await ingest_docs(seeded_db, tmp_path, idx)
    async with UnitOfWork(seeded_db) as uow:
        customer = Customer(full_name="سلمى أحمد", first_name="سلمى", phone_e164="+201055544433",
                            email="s@example.com", password_hash="x")
        uow.session.add(customer)
        await uow.commit()
    caller = Caller(customer_id=customer.id, conversation_id=None)
    async with Client(build_knowledge_server(scoped(seeded_db, idx, min_score=0.3), caller=lambda: caller)) as c:
        yield c


async def _call(client: Client[Any], args: dict[str, Any]) -> dict[str, Any]:
    result = await client.call_tool("search_knowledge", args)
    assert result.structured_content is not None
    return result.structured_content


async def test_exposes_one_read_only_tool(client: Client[Any]) -> None:
    tools = await client.list_tools()
    assert [t.name for t in tools] == ["search_knowledge"]
    assert tools[0].annotations is not None and tools[0].annotations.read_only_hint
    assert set(tools[0].input_schema["properties"]) == {"question", "original_text", "unit_codes", "project"}


async def test_found_comes_with_citations_and_the_pricing_rule(client: Client[Any]) -> None:
    out = await _call(client, {"question": "هل مسموح بالحيوانات الأليفة في المشروع؟",
                               "original_text": "ينفع أجيب الكلب معايا؟"})
    assert out["scope"] == "only"                                    # only دليل has documents here
    [answer] = out["answers"]
    assert (answer["project_code"], answer["project_name_ar"], answer["result"]["status"]) == \
        ("DALEEL", "دليل", "found")
    assert answer["result"]["passages"][0]["citation"]["document"] == "الأسئلة الشائعة"
    assert "pricing tools" in out["instruction"] and "دليل" in out["instruction"]

    about = await _call(client, {"question": "هل مسموح بالحيوانات الأليفة في المشروع؟", "unit_codes": ["c-121"]})
    assert about["scope"] == "units" and about["answers"][0]["applies_to"] == ["C-121"]


async def test_no_source_tells_the_agent_not_to_guess(client: Client[Any]) -> None:
    out = await _call(client, {"question": "عندكم مطعم سوشي ياباني؟"})
    assert out["answers"][0]["result"] == {"status": "no_source", "passages": []}
    assert "Do NOT guess" in out["instruction"] and "Never promise" in out["instruction"]


async def test_input_is_validated(client: Client[Any]) -> None:
    with pytest.raises(ToolError):
        await client.call_tool("search_knowledge", {"question": "x"})
    with pytest.raises(ToolError):
        await client.call_tool("search_knowledge", {"question": "سؤال واضح", "customer_id": "abc"})
    with pytest.raises(ToolError):                                    # a unit that doesn't exist: no guessing
        await client.call_tool("search_knowledge", {"question": "سؤال واضح", "unit_codes": ["Z-999"]})
