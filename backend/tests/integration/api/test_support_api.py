"""الدعم الفني over HTTP: the customer's chat, the team's shared inbox, two team members replying at once (409 and
"ابعت ردي برضه"), who is typing, closing and opening again, unread replies, the one fixed email, the per-customer
limit, team-only routes, one customer never seeing another's chat, and erasing a customer. Real MySQL + Redis."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select, update

from daleel.db.models import Customer, SupportMessage, SupportThread
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep

MINE = "/api/v1/support"
DESK = "/api/v1/staff/support"


async def test_a_chat_from_the_first_message_to_closed(api: Api) -> None:
    _, salma = await api.customer(1)
    _, nour = await rep(api, "نور حسن", "01011111111")

    empty = (await api.http.get(MINE, headers=salma)).json()
    assert empty["messages"] == [] and empty["hours_ar"] == "من السبت للخميس، من 9 الصبح لـ 6 المسا"
    assert (await api.http.post(f"{MINE}/messages", headers=salma, json={"body": "  "})).status_code == 422
    r = await api.http.post(f"{MINE}/messages", headers=salma, json={"body": "مش عارفة أغيّر رقم موبايلي"})
    assert r.status_code == 201 and r.json()["mine"] is True

    inbox = (await api.http.get(DESK, headers=nour)).json()
    [row] = inbox["rows"]
    assert row["state"] == "new" and row["customer_name"] == "سلمى محمد" and row["waiting_ar"]
    assert row["preview"] == "مش عارفة أغيّر رقم موبايلي" and inbox["counts"] == {"waiting": 1, "answered": 0,
                                                                                    "closed": 0}
    assert (await api.http.get(f"{DESK}/count", headers=nour)).json() == {"waiting": 1}

    t = (await api.http.get(f"{DESK}/{row['id']}", headers=nour)).json()
    assert t["customer"]["phone"] == "01012345601" and t["typing"] == [] and t["state"] == "new"
    assert (await api.http.get(MINE, headers=salma)).json()["team_seen_id"] == t["last_id"]   # "اتقرت"

    r = await api.http.post(f"{DESK}/{row['id']}/messages", headers=nour,
                            json={"body": "من بياناتي، دوسي على تعديل جنب الرقم.", "seen_id": t["last_id"]})
    assert r.status_code == 201 and r.json()["staff_name"] == "نور حسن"
    assert (await api.http.get(f"{MINE}/unread", headers=salma)).json() == {"unread": 1}
    mine = (await api.http.get(MINE, headers=salma, params={"after": t["last_id"]})).json()
    assert [(m["mine"], m["who"]) for m in mine["messages"]] == [(False, "نور")]     # the first name only
    assert (await api.http.get(f"{MINE}/unread", headers=salma)).json() == {"unread": 0}
    answered = (await api.http.get(DESK, headers=nour, params={"tab": "answered"})).json()
    assert [(x["state"], x["last_staff"]) for x in answered["rows"]] == [("answered", "نور")]

    closed = (await api.http.post(f"{DESK}/{row['id']}/close", headers=nour)).json()
    assert closed["state"] == "closed" and (await api.http.get(MINE, headers=salma)).json()["closed"] is True
    await api.http.post(f"{MINE}/messages", headers=salma, json={"body": "لسه مش ظاهر"})      # opens it again
    again = (await api.http.get(DESK, headers=nour)).json()
    assert [x["state"] for x in again["rows"]] == ["waiting"] and again["counts"]["closed"] == 0


async def test_two_team_members_reply_at_once(api: Api) -> None:
    _, salma = await api.customer(1)
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, hiba = await rep(api, "هبة علي", "01022222222")
    await api.http.post(f"{MINE}/messages", headers=salma, json={"body": "الكود مش بيوصلني"})
    [row] = (await api.http.get(DESK, headers=nour)).json()["rows"]
    seen = (await api.http.get(f"{DESK}/{row['id']}", headers=nour)).json()["last_id"]
    assert (await api.http.get(f"{DESK}/{row['id']}", headers=hiba)).json()["last_id"] == seen

    assert (await api.http.post(f"{DESK}/{row['id']}/typing", headers=hiba)).status_code == 204
    assert (await api.http.get(f"{DESK}/{row['id']}", headers=nour)).json()["typing"] == ["هبة"]
    assert (await api.http.get(f"{DESK}/{row['id']}", headers=hiba)).json()["typing"] == []     # not herself

    first = await api.http.post(f"{DESK}/{row['id']}/messages", headers=hiba,
                                json={"body": "جربي تاني بعد دقيقة.", "seen_id": seen})
    assert first.status_code == 201
    assert (await api.http.get(f"{DESK}/{row['id']}", headers=nour)).json()["typing"] == []     # she sent it
    late = await api.http.post(f"{DESK}/{row['id']}/messages", headers=nour,
                               json={"body": "هبعتلك كود جديد.", "seen_id": seen})
    assert late.status_code == 409 and late.json()["error"]["code"] == "someone_replied"
    assert "هبة" in late.json()["error"]["message_ar"]
    forced = await api.http.post(f"{DESK}/{row['id']}/messages", headers=nour,
                                 json={"body": "هبعتلك كود جديد.", "seen_id": seen, "force": True})
    assert forced.status_code == 201
    newest = forced.json()["id"]
    ok = await api.http.post(f"{DESK}/{row['id']}/messages", headers=nour,     # my own replies never block me
                             json={"body": "وصلك؟", "seen_id": newest})
    assert ok.status_code == 201
    t = (await api.http.get(f"{DESK}/{row['id']}", headers=hiba)).json()
    assert [(m["author"], m["staff_name"], m["mine"]) for m in t["messages"]] == [
        ("customer", None, False), ("staff", "هبة علي", True), ("staff", "نور حسن", False),
        ("staff", "نور حسن", False)]


async def test_the_email_only_when_she_is_away_and_never_the_reply(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    _, nour = await rep(api, "نور حسن", "01011111111")
    await api.http.post(f"{MINE}/messages", headers=salma, json={"body": "الصفحة بتقفل لوحدها"})
    [row] = (await api.http.get(DESK, headers=nour)).json()["rows"]
    url = f"{DESK}/{row['id']}/messages"

    await api.http.get(MINE, headers=salma)                                     # she's on the page: no email
    assert (await api.http.post(url, headers=nour, json={"body": "بنبص عليها", "force": True})).status_code == 201
    assert api.mail.sent == []

    away = api.container.clock.now_utc() - timedelta(minutes=10)
    async with api.db.session() as s:
        await s.execute(update(SupportThread).values(customer_read_at=away))
        await s.commit()
    r = await api.http.post(url, headers=nour, json={"body": "رقم الطلب السري 4471", "force": True})
    assert r.status_code == 201
    assert api.mail.sent == []                                                  # she has an unread reply already

    await api.http.get(MINE, headers=salma)
    async with api.db.session() as s:
        await s.execute(update(SupportThread).values(customer_read_at=away))
        await s.commit()
    await api.http.post(url, headers=nour, json={"body": "اتصلحت، جربي تاني", "force": True})
    [(to, email, kind)] = api.mail.sent
    async with api.db.session() as s:
        address = await s.scalar(select(Customer.email).where(Customer.id == salma_id))
    assert (to.value, kind) == (address, "support_answered") and "/support" in email.html
    assert "اتصلحت" not in email.html and "اتصلحت" not in email.text           # never the typed reply


async def test_limits_access_and_another_customer(api: Api) -> None:
    _, salma = await api.customer(1)
    _, mona = await api.customer(2)
    _, nour = await rep(api, "نور حسن", "01011111111")
    assert (await api.http.get(DESK, headers=salma)).status_code in (401, 403)          # the team's only
    assert (await api.http.get(MINE, headers=nour)).status_code in (401, 403)
    assert (await api.http.post(f"{MINE}/messages", headers=salma, json={"body": "ا" * 2001})).status_code == 422

    await api.http.post(f"{MINE}/messages", headers=salma, json={"body": "سر سلمى"})
    assert (await api.http.get(MINE, headers=mona)).json()["messages"] == []
    [row] = (await api.http.get(DESK, headers=nour)).json()["rows"]
    await api.http.post(f"{DESK}/{row['id']}/messages", headers=nour, json={"body": "رد لسلمى", "seen_id": None})
    assert (await api.http.get(f"{MINE}/unread", headers=mona)).json() == {"unread": 0}

    for n in range(19):                                                         # 20 in 10 minutes
        assert (await api.http.post(f"{MINE}/messages", headers=salma, json={"body": f"رسالة {n}"})).status_code == 201
    over = await api.http.post(f"{MINE}/messages", headers=salma, json={"body": "كمان"})
    assert over.status_code == 429


async def test_erasing_the_customer_takes_her_support_chat(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    await api.http.post(f"{MINE}/messages", headers=salma, json={"body": "رقمي 01012345601"})
    r = await api.http.post(f"/api/v1/staff/customers/{salma_id}/erase", headers=admin,
                            json={"confirm": "01012345601"})
    assert r.status_code == 204, r.text
    async with api.db.session() as s:
        for model in (SupportThread, SupportMessage):
            assert await s.scalar(select(func.count()).select_from(model)) == 0, model
    assert (await api.http.get(DESK, headers=admin)).json()["rows"] == []
