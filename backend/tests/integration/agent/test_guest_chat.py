"""A visitor's ONE message before signing up (batch 2-c), over HTTP: the guest cookie, the one-turn rule, the
limits, reading it back after a reload, and moving it to the account on sign-up — real MySQL, Redis and MCP
servers, a scripted model (no OpenAI calls)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update

import daleel.services.guests as guests_module
from daleel.db.models import Conversation, Customer, Lead, LeadPreference
from daleel.domain.enums import PreferenceField, PreferenceStatus
from tests.integration.agent.test_chat_api import WANT_3BR, Build, ChatApi, events_of
from tests.integration.agent.test_streaming import reply, search_then

ORIGIN = {"Origin": "http://localhost:5173"}
GUEST = "/api/v1/chat/guest/messages"


async def guest_send(api: ChatApi, text: str, **headers: str) -> Any:
    return await api.http.post(GUEST, headers=ORIGIN | headers, json={"text": text})


def _answer(best: str, _: Any) -> Any:
    return reply(f"أنسب حاجة {best}.", ["ورّيني خطط السداد"])


async def test_a_visitor_gets_one_real_answer_then_is_asked_to_sign_up(stack: Build, chat_api: Any) -> None:
    api = await chat_api(stack(search_then(_answer)))
    r = await guest_send(api, WANT_3BR)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    cookie = r.headers["set-cookie"]
    assert "daleel_guest=" in cookie and "HttpOnly" in cookie and "Path=/api/v1/chat" in cookie
    assert "Max-Age=604800" in cookie and "samesite=lax" in cookie.lower()
    done = events_of(r.text)[-1][1]
    assert done["text"] == "أنسب حاجة B-418." and done["cards"][0]["code"] == "B-418"

    async with api.db.session() as s:
        guest = (await s.scalars(select(Customer).where(Customer.is_guest.is_(True)))).one()
    assert guest.first_name == "" and guest.email is None and guest.phone_e164 is None
    assert guest.guest_key_hash is not None and len(guest.guest_key_hash) == 64
    assert api.http.cookies.get("daleel_guest") not in guest.guest_key_hash          # only the hash is stored

    r = await guest_send(api, "طب وخطط السداد؟")                                       # the second message
    assert r.status_code == 403 and r.json()["error"]["code"] == "sign_up_required"
    assert "اعمل حساب" in r.json()["error"]["message_ar"]

    r = await api.http.get("/api/v1/chat/guest")                                      # after a reload
    assert r.status_code == 200
    page = r.json()
    assert [m["role"] for m in page["messages"]] == ["customer", "assistant"]
    assert page["messages"][1]["cards"][0]["code"] == "B-418"


async def test_the_guest_endpoints_refuse_what_they_must(stack: Build, chat_api: Any,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    api = await chat_api(stack(lambda *_: _hello()))
    r = await api.http.post(GUEST, json={"text": "أهلًا"})                              # no Origin: another site
    assert r.status_code == 403 and "daleel_guest" not in r.headers.get("set-cookie", "")

    r = await guest_send(api, "   ")                                                  # checked before the turn
    assert r.status_code == 422 and api.http.cookies.get("daleel_guest") is None
    r = await guest_send(api, "ا" * 2001)
    assert r.status_code == 422

    assert (await api.http.get("/api/v1/chat/guest")).status_code == 404                # no guest yet

    monkeypatch.setattr(guests_module, "NEW_PER_IP", (1, 86_400))
    assert (await guest_send(api, "أهلًا")).status_code == 200
    api.http.cookies.clear()                                                          # a new browser, same IP
    r = await guest_send(api, "أهلًا")
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


async def test_too_many_guests_this_hour_asks_to_sign_up(stack: Build, chat_api: Any,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    api = await chat_api(stack(lambda *_: _hello()))
    monkeypatch.setattr(guests_module, "TURNS_PER_HOUR", (0, 3_600))
    r = await guest_send(api, "أهلًا")
    assert r.status_code == 403 and r.json()["error"]["message_ar"] == guests_module.BUSY_AR
    monkeypatch.setattr(guests_module, "TURNS_PER_HOUR", (300, 3_600))
    assert (await guest_send(api, "أهلًا")).status_code == 200                          # the turn was given back


async def test_signing_up_moves_the_conversation_to_the_account(stack: Build, chat_api: Any) -> None:
    api = await chat_api(stack(search_then(_answer)))
    first = events_of((await guest_send(api, WANT_3BR)).text)[-1][1]
    conversation = first["conversation_id"]
    async with api.db.session() as s:
        guest_id = await s.scalar(select(Customer.id).where(Customer.is_guest.is_(True)))
        guest_lead = await s.scalar(select(Lead.id).where(Lead.customer_id == guest_id))
    assert guest_id is not None and guest_lead is not None

    salma_id, salma = await api.customer("سلمى", 1)                                    # signed up just now
    async with api.db.session() as s:                                                  # what each of them said
        s.add(LeadPreference(lead_id=guest_lead, field=PreferenceField.BUDGET_TOTAL, value="9000000",
                             status=PreferenceStatus.STATED, updated_at=datetime.now(UTC)))
        await s.commit()

    r = await api.http.post("/api/v1/chat/claim", headers=salma)                       # no Origin
    assert r.status_code == 403
    r = await api.http.post("/api/v1/chat/claim", headers=salma | ORIGIN)
    assert r.status_code == 200 and r.json() == {"conversation_id": conversation}
    assert 'daleel_guest=""' in r.headers["set-cookie"] or "Max-Age=0" in r.headers["set-cookie"]

    async with api.db.session() as s:
        assert await s.scalar(select(func.count()).select_from(Customer).where(Customer.is_guest.is_(True))) == 0
        owner = await s.scalar(select(Lead.customer_id).join(Conversation, Conversation.lead_id == Lead.id)
                               .where(Conversation.id == uuid.UUID(conversation)))
        prefs = (await s.scalars(select(LeadPreference).join(Lead, LeadPreference.lead_id == Lead.id)
                                 .where(Lead.customer_id == salma_id))).all()
    assert owner == salma_id
    assert {(p.field, p.value) for p in prefs} == {(PreferenceField.BUDGET_TOTAL, "9000000")}

    r = await api.http.get(f"/api/v1/chat/conversations/{conversation}/messages", headers=salma)
    assert [m["role"] for m in r.json()["messages"]] == ["customer", "assistant"]
    r = await api.http.post("/api/v1/chat/messages", headers=salma,                    # she carries on
                            json={"text": "تمام، ورّيني خطط السداد", "conversation_id": conversation})
    assert r.status_code == 200 and events_of(r.text)[-1][1]["is_new_conversation"] is False

    assert api.http.cookies.get("daleel_guest") is None                               # the cookie was dropped
    api.http.cookies.set("daleel_guest", "made-up", domain="test", path="/api/v1/chat")
    r = await api.http.post("/api/v1/chat/claim", headers=salma | ORIGIN)              # a made-up key: nothing
    assert r.json() == {"conversation_id": None}


async def test_old_guests_are_purged(chat_api: Any, stack: Build) -> None:
    api = await chat_api(stack(lambda *_: _hello()))
    conversation = events_of((await guest_send(api, "أهلًا")).text)[-1][1]["conversation_id"]
    assert await api.container.guests.purge() == 0                                     # still fresh
    async with api.db.session() as s:
        await s.execute(update(Customer).where(Customer.is_guest.is_(True))
                        .values(created_at=datetime.now(UTC) - timedelta(days=8)))
        await s.commit()
    assert (await api.http.get("/api/v1/chat/guest")).status_code == 404               # expired = gone
    assert await api.container.guests.purge() == 1
    async with api.db.session() as s:
        assert await s.get(Conversation, uuid.UUID(conversation)) is None               # its chat went with it


async def _hello() -> Any:
    return reply("أهلًا بيك، بتدوّر على إيه؟", [])
