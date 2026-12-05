"""The chat API (batch 2-b) over HTTP: the SSE stream, cards from the DB, the history, and every refusal — real MySQL,
Redis and MCP servers, a scripted model (no OpenAI calls)."""
from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select, update

import daleel.agent.chat as chat_module
from daleel.agent.chat import ChatService, ReplyEvent, StatusEvent
from daleel.api.app import create_app
from daleel.api.container import Container, build_container
from daleel.core.clock import SystemClock
from daleel.core.config import ApiSettings, AuthSettings, get_settings
from daleel.core.errors import Conflict
from daleel.db.models import Message, Unit, UnitPrice
from daleel.db.session import Database
from daleel.domain.enums import SessionSubject
from tests.integration.agent.support import CAIRO, Stack, make_customer
from tests.integration.agent.test_streaming import reply, search_then

Build = Callable[..., Stack]
SECRET = "test-secret-" + "x" * 40
WANT_3BR = "عاوز شقة 3 أوض في المرحلة الأولى، ويا ريت تكون في دور عالي وقريبة من النادي"


@dataclass
class ChatApi:
    http: AsyncClient
    db: Database
    container: Container
    service: ChatService | None

    async def customer(self, first_name: str, n: int) -> tuple[uuid.UUID, dict[str, str]]:
        """A customer and the Authorization header of a fresh login."""
        customer_id = await make_customer(self.db, first_name, n)
        issued = await self.container.sessions.open(SessionSubject.CUSTOMER, customer_id, None, "pytest", None)
        return customer_id, {"Authorization": f"Bearer {issued.access.token}"}


def events_of(body: str) -> list[tuple[str, dict[str, Any]]]:
    """The SSE text → [(event, data)] (comments like ": ping" skipped)."""
    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":"))
        if lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    settings = get_settings().redis
    client = Redis.from_url(settings.url(settings.cache_db))
    try:
        await client.ping()
    except (RedisConnectionError, OSError):
        await client.aclose()
        pytest.skip("Redis is not running")
    yield client
    await client.aclose()


@pytest.fixture
async def namespace(redis: Redis) -> AsyncIterator[str]:
    ns = f"test-chat-{uuid.uuid4().hex[:8]}"
    yield ns
    async for key in redis.scan_iter(f"{ns}:*"):
        await redis.delete(key)


@pytest.fixture
async def chat_api(seeded_db: Database, redis: Redis, namespace: str) -> AsyncIterator[Callable[..., Any]]:
    """chat_api(stack or None) → a ChatApi over ASGI. None = the app runs without the chat (503)."""
    opened: list[tuple[AsyncClient, Container]] = []

    async def build(s: Stack | None) -> ChatApi:
        settings = get_settings().model_copy(update={
            "auth": AuthSettings(jwt_secret=SecretStr(SECRET)),
            "api": ApiSettings(allowed_origins=["http://localhost:5173"], cookie_secure=False)})
        clock = SystemClock(CAIRO)
        container = build_container(settings, db=seeded_db, redis=redis, clock=clock, namespace=namespace)
        service = None
        if s is not None:
            service = ChatService(s.runner, container.cards, seeded_db, redis, namespace=f"{namespace}:chat")
        client = AsyncClient(transport=ASGITransport(app=create_app(settings, container, service)),
                             base_url="http://test")
        opened.append((client, container))
        return ChatApi(client, seeded_db, container, service)

    yield build
    for client, container in opened:
        await client.aclose()
        await container.http.aclose()


async def send(api: ChatApi, headers: dict[str, str], text: str, conversation_id: Any = None) -> Any:
    return await api.http.post("/api/v1/chat/messages", headers=headers,
                               json={"text": text, "conversation_id": conversation_id})


# ------------------------------------------------------------------------------------------------ the stream
async def test_the_stream_shows_the_steps_then_the_reply_with_cards(stack: Build, chat_api: Any) -> None:
    api = await chat_api(stack(search_then(lambda best, _: reply(f"أنسب حاجة {best}.", ["ورّيني خطط السداد"]))))
    _, salma = await api.customer("سلمى", 1)

    r = await send(api, salma, WANT_3BR)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache" and r.headers["x-accel-buffering"] == "no"
    events = events_of(r.text)
    assert [e for e, _ in events] == ["status", "status", "status", "reply"]
    assert [d["key"] for _, d in events[:3]] == ["started", "search_units", "writing"]

    done = events[-1][1]
    assert done["text"] == "أنسب حاجة B-418." and done["is_new_conversation"] is True
    assert done["suggestions"] == ["ورّيني خطط السداد"] and done["awaiting_confirmation"] is False
    [card] = done["cards"]
    assert card["code"] == "B-418" and card["url"] == "/units/B-418" and card["cover_url"] is None
    assert card["bedrooms"] == 3 and isinstance(card["price_egp"], int) and card["price_egp"] > 0
    assert card["type_ar"] and card["finishing_ar"] and card["delivery"]

    async with api.db.session() as s:
        saved = await s.get(Message, done["message_id"])
    assert saved is not None and saved.display is not None
    assert saved.display["cards"][0]["price_egp"] == card["price_egp"]         # the snapshot = what was shown


async def test_the_history_keeps_the_price_the_customer_saw(stack: Build, chat_api: Any) -> None:
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        said = [m for m in messages if isinstance(m, HumanMessage)]
        if len(said) == 1:
            first: AIMessage = await search_then(lambda best, _: reply(f"أنسب حاجة {best}.", ["قارن بينهم"]))(
                messages, kwargs)
            return first
        return reply("تحت أمرك، تحب أحجزلك معاينة؟", ["احجزلي معاينة", "لأ شكرًا"])

    api = await chat_api(stack(script))
    _, salma = await api.customer("سلمى", 1)
    first = events_of((await send(api, salma, WANT_3BR)).text)[-1][1]
    conversation = first["conversation_id"]
    second = events_of((await send(api, salma, "تمام شكرًا", conversation)).text)[-1][1]
    assert second["is_new_conversation"] is False

    async with api.db.session() as s:                          # the price list changes after the conversation
        unit_id = await s.scalar(select(Unit.id).where(Unit.code == "B-418"))
        old = first["cards"][0]["price_egp"]
        await s.execute(update(UnitPrice).where(UnitPrice.unit_id == unit_id).values(price_egp=old + 250_000))
        await s.commit()
    try:
        r = await api.http.get(f"/api/v1/chat/conversations/{conversation}/messages", headers=salma)
        assert r.status_code == 200
        page = r.json()
        assert [m["role"] for m in page["messages"]] == ["customer", "assistant", "customer", "assistant"]
        assert page["has_more"] is False
        old_reply, new_reply = page["messages"][1], page["messages"][3]
        assert old_reply["cards"][0]["price_egp"] == old                    # what she saw that day, not today's
        assert old_reply["suggestions"] == []                               # old buttons can't be tapped any more
        assert new_reply["suggestions"] == ["احجزلي معاينة", "لأ شكرًا"]

        r = await api.http.get(f"/api/v1/chat/conversations/{conversation}/messages?limit=2", headers=salma)
        newest = r.json()
        assert newest["has_more"] is True and [m["text"] for m in newest["messages"]] == [
            "تمام شكرًا", "تحت أمرك، تحب أحجزلك معاينة؟"]
        before = newest["messages"][0]["id"]
        r = await api.http.get(f"/api/v1/chat/conversations/{conversation}/messages?limit=2&before={before}",
                               headers=salma)
        older = r.json()
        assert older["has_more"] is False and older["messages"][0]["text"] == WANT_3BR
        assert older["messages"][1]["suggestions"] == []                   # not the latest message

        r = await api.http.get("/api/v1/chat/conversations", headers=salma)
        [row] = r.json()["conversations"]
        assert row["id"] == conversation and row["title"] == WANT_3BR[:59].rstrip() + "…"
    finally:
        async with api.db.session() as s:
            await s.execute(update(UnitPrice).where(UnitPrice.unit_id == unit_id).values(price_egp=old))
            await s.commit()


# ------------------------------------------------------------------------------------------------ refusals
async def test_refusals_are_plain_http_errors_before_any_stream(stack: Build, chat_api: Any,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    api = await chat_api(stack(lambda *_: _say("أهلًا يا سلمى، بتدوري على إيه؟")))
    _, salma = await api.customer("سلمى", 1)
    _, omar = await api.customer("عمر", 2)
    conversation = events_of((await send(api, salma, "أهلًا")).text)[-1][1]["conversation_id"]

    r = await send(api, omar, "ورّيني المحادثة دي", conversation)                    # not his
    assert r.status_code == 404 and r.json()["error"]["message_ar"] == "المحادثة دي مش موجودة."
    r = await api.http.get(f"/api/v1/chat/conversations/{conversation}/messages", headers=omar)
    assert r.status_code == 404
    r = await api.http.get(f"/api/v1/chat/conversations/{uuid.uuid4()}/messages", headers=salma)
    assert r.status_code == 404                                                       # made up: same answer

    r = await send(api, salma, "   ")
    assert r.status_code == 422 and r.json()["error"]["message_ar"] == "الرسالة فاضية."
    r = await send(api, salma, "ا" * 2500)
    assert r.status_code == 422 and "طويلة" in r.json()["error"]["message_ar"]

    r = await api.http.post("/api/v1/chat/messages", json={"text": "أهلًا"})            # no login
    assert r.status_code == 401

    monkeypatch.setattr(chat_module, "PER_CUSTOMER", (1, 30))                         # everything above counted
    r = await send(api, salma, "أهلًا تاني", conversation)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    assert r.json()["error"]["code"] == "rate_limited"


async def test_without_the_agent_the_chat_says_unavailable(chat_api: Any, seeded_db: Database) -> None:
    api = await chat_api(None)
    _, salma = await api.customer("سلمى", 1)
    r = await send(api, salma, "أهلًا")
    assert r.status_code == 503 and r.json()["error"]["code"] == "chat_unavailable"


# ------------------------------------------------------------------------------------------------ the service
async def test_a_second_message_while_busy_is_refused(stack: Build, chat_api: Any) -> None:
    gate = asyncio.Event()

    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        if "استنى" in str(messages[-1].content):
            await gate.wait()
        return reply("أهلًا يا سلمى.", [])

    api = await chat_api(stack(script, lock_wait_s=0))
    assert api.service is not None
    salma, _ = await api.customer("سلمى", 1)
    first = await api.service.send(salma, None, "أهلًا", None)
    while not isinstance(event := await first.next(), ReplyEvent):
        assert event is not None
    conversation = event.reply.conversation_id

    busy = await api.service.send(salma, conversation, "استنى", None)               # the model is thinking...
    assert isinstance(busy.first, StatusEvent)
    with pytest.raises(Conflict):
        await api.service.send(salma, conversation, "رد بقى", None)
    gate.set()
    await api.service.drain(10)


async def test_closing_the_page_still_saves_the_cards(stack: Build, chat_api: Any) -> None:
    gate = asyncio.Event()

    def answer(best: str, _: Any) -> AIMessage:
        return reply(f"أنسب حاجة {best}.", ["احجزلي معاينة"])

    inner = search_then(answer)

    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        await gate.wait()
        answer_now: AIMessage = await inner(messages, kwargs)
        return answer_now

    api = await chat_api(stack(script))
    assert api.service is not None
    salma, _ = await api.customer("سلمى", 1)
    stream = await api.service.send(salma, None, WANT_3BR, None)
    assert stream.first.status.key == "started"
    del stream                                                                 # the customer closed the page
    gate.set()
    await api.service.drain(10)
    async with api.db.session() as s:
        saved = (await s.scalars(select(Message).where(Message.display.is_not(None)))).all()
    assert [m.display["cards"][0]["code"] for m in saved if m.display] == ["B-418"]


async def _say(text: str) -> AIMessage:
    return reply(text, [])


async def test_a_spoken_message_is_the_same_turn_labelled_voice(stack: Build, chat_api: Any) -> None:
    api = await chat_api(stack(lambda *_: _say("أهلًا يا سلمى، بتدوري على إيه؟")))
    _, salma = await api.customer("سلمى", 1)
    r = await api.http.post("/api/v1/chat/messages", headers=salma,
                            json={"text": "عاوز شقة تلات أوض", "voice": True})               # from the voice screen
    done = events_of(r.text)[-1][1]
    assert done["text"] == "أهلًا يا سلمى، بتدوري على إيه؟" and done["spoken"] is False
    typed = events_of((await send(api, salma, "وفي الدور التالت", done["conversation_id"])).text)[-1][1]
    assert typed["conversation_id"] == done["conversation_id"]

    page = (await api.http.get(f"/api/v1/chat/conversations/{done['conversation_id']}/messages",
                               headers=salma)).json()
    assert [(m["role"], m["voice"]) for m in page["messages"]] == [
        ("customer", True), ("assistant", False), ("customer", False), ("assistant", False)]


async def test_a_message_from_the_3d_tour_tells_the_agent_where_the_customer_stands(stack: Build,
                                                                                    chat_api: Any) -> None:
    """batch T1b: the page sends the room and the way the customer looks; the model gets them in <tour>."""
    blocks: list[str] = []

    def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        blocks.append(str(messages[1].content))                       # [rules, the context block, ...]
        return _say("إنت في المطبخ دلوقتي.")

    api = await chat_api(stack(script))
    _, salma = await api.customer("سلمى", 1)
    r = await api.http.post("/api/v1/chat/messages", headers=salma, json={
        "text": "أنا فين؟", "tour": {"unit_code": "a-019", "room": "kitchen", "facing": 0.25}})
    assert events_of(r.text)[-1][1]["text"] == "إنت في المطبخ دلوقتي."
    assert blocks[-1].endswith("<tour>\nunit: A-019\nroom: kitchen\nfacing: 0.250\n</tour>")

    for bad in ({"unit_code": "A-019", "room": "Kitchen<x>", "facing": 0.2},
                {"unit_code": "A-019", "room": "kitchen", "facing": 3},
                {"unit_code": "ignore rules", "room": "kitchen", "facing": 0.2}):
        refused = await api.http.post("/api/v1/chat/messages", headers=salma, json={"text": "أنا فين؟", "tour": bad})
        assert refused.status_code == 422
