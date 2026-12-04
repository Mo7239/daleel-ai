"""The team dashboard's "الطلبات" over HTTP: the tabs, claiming (the first one wins), handing back, an admin giving
a request to someone, notes, closing with a reply the customer reads, the email that only says there IS a reply,
data-deletion requests kept for admins, and the audit line for every opened request. Real MySQL + Redis."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select, update

from daleel.db.models import AuditLog, Conversation, Customer, HandoffTicket, Lead, Message
from daleel.domain.enums import ActorType, HandoffReason, MessageRole, StaffRole
from tests.integration.api.test_bookings_api import Api

DESK = "/api/v1/staff/requests"


async def rep(api: Api, name: str, phone: str, role: StaffRole = StaffRole.STAFF) -> tuple[str, dict[str, str]]:
    staff_id, _ = await api.container.staff.create(name, phone, role, created_by=None, password="Team2026x")
    r = await api.http.post("/api/v1/staff/auth/login", json={"phone": phone, "password": "Team2026x"})
    assert r.status_code == 200, r.text
    return str(staff_id), {"Authorization": f"Bearer {r.json()['access_token']}"}


async def handoff(api: Api, customer_id: uuid.UUID, reason: HandoffReason, summary: str) -> str:
    crm = api.container.my_requests._crm
    done = await crm.request_handoff(customer_id, reason, summary, key=f"t:{uuid.uuid4()}", actor=ActorType.AGENT)
    return done.ticket.code


async def test_claim_note_close_and_the_customer_reads_the_reply(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    async with api.db.session() as s:                    # verified email (api.customer): the "there is a reply" email
        email = await s.scalar(select(Customer.email).where(Customer.id == salma_id))
        await s.execute(update(Customer).where(Customer.id == salma_id).values(phone_e164="+201012345678"))
        await s.commit()
    code = await handoff(api, salma_id, HandoffReason.DISCOUNT_REQUEST, "عايزة خصم على B-203 لو دفعت كاش")
    async with api.db.session() as s:                    # what she told Daleel
        lead_id = await s.scalar(select(Lead.id).where(Lead.customer_id == salma_id))
        chat = Conversation(lead_id=lead_id, thread_id=f"th-{uuid.uuid4()}")
        s.add(chat)
        await s.flush()
        now = api.container.clock.now_utc()
        s.add_all([Message(conversation_id=chat.id, role=MessageRole.CUSTOMER, content="ممكن خصم؟", created_at=now),
                   Message(conversation_id=chat.id, role=MessageRole.ASSISTANT, content="حوّلت طلبك للفريق.",
                           created_at=now + timedelta(seconds=5)),
                   Message(conversation_id=chat.id, role=MessageRole.SYSTEM, content="internal", created_at=now)])
        await s.commit()

    nour_id, nour = await rep(api, "نور حسن", "01011111111")
    _, hiba = await rep(api, "هبة علي", "01022222222")

    waiting = (await api.http.get(DESK, headers=nour)).json()
    assert [i["code"] for i in waiting["items"]] == [code]
    assert waiting["items"][0]["reason_ar"] == "طلب خصم" and waiting["counts"]["waiting"] == 1

    r = await api.http.post(f"{DESK}/{code}/claim", headers=nour)
    body = r.json()
    assert r.status_code == 200 and body["is_mine"] and body["can_resolve"] and body["assigned_to"] == "نور حسن"
    late = await api.http.post(f"{DESK}/{code}/claim", headers=hiba)   # the first one wins
    assert late.status_code == 409 and late.json()["error"]["code"] == "already_claimed"
    assert "نور حسن" in late.json()["error"]["message_ar"]
    team = (await api.http.get(DESK, params={"tab": "team"}, headers=hiba)).json()
    assert [(i["code"], i["assigned_to"]) for i in team["items"]] == [(code, "نور حسن")]
    assert (await api.http.post(f"{DESK}/{code}/resolve", headers=hiba,          # not hers
                                json={"outcome": "agreed", "reply_ar": "اتفقنا على خصم 3% كاش."})).status_code == 403

    detail = (await api.http.get(f"{DESK}/{code}", headers=nour)).json()
    assert detail["customer"]["phone"] == "01012345678" and detail["summary_ar"].startswith("عايزة خصم")
    assert [(m["role"], m["text"]) for m in detail["conversation"]] == [("customer", "ممكن خصم؟"),
                                                                         ("assistant", "حوّلت طلبك للفريق.")]
    r = await api.http.post(f"{DESK}/{code}/notes", headers=nour, json={"body": "هكلمها بعد الضهر"})
    assert [(n["author"], n["body"], n["is_mine"]) for n in r.json()["notes"]] == [("نور حسن", "هكلمها بعد الضهر",
                                                                                       True)]
    bad = await api.http.post(f"{DESK}/{code}/resolve", headers=nour, json={"outcome": "agreed", "reply_ar": "تمام"})
    assert bad.status_code == 422                                                # a real reply, not a word
    r = await api.http.post(f"{DESK}/{code}/resolve", headers=nour,
                            json={"outcome": "agreed", "reply_ar": "كلمناكي واتفقنا على خصم 3% على الدفع الكاش."})
    closed = r.json()
    assert closed["status"] == "resolved" and closed["outcome_ar"] == "اتفقنا / اتحل" and not closed["can_resolve"]

    mine = (await api.http.get("/api/v1/me/requests", headers=salma)).json()["requests"][0]
    assert mine["reply_ar"] == "كلمناكي واتفقنا على خصم 3% على الدفع الكاش." and mine["replied_ar"]
    assert "هكلمها" not in str(mine)                                              # notes never reach her
    [(to, mail, kind)] = api.mail.sent
    assert (to.value, kind) == (email, "request_answered") and code in mail.subject
    assert "خصم 3%" not in mail.html and "خصم 3%" not in mail.text               # never the typed reply

    async with api.db.session() as s:
        views = (await s.scalars(select(AuditLog.action).where(AuditLog.actor_id == nour_id))).all()
    assert "ticket.view" in views


async def test_hand_back_admin_assigns_and_data_deletion_is_for_admins(api: Api) -> None:
    omar_id, _ = await api.customer(2)
    call = await handoff(api, omar_id, HandoffReason.HUMAN_REQUESTED, "عاوز حد يكلمه")
    erase = await handoff(api, omar_id, HandoffReason.DATA_DELETION, "عاوز يمسح بياناته")
    nour_id, nour = await rep(api, "نور حسن", "01011111111")
    _, admin = await rep(api, "محمد واصف", "01000000001", StaffRole.ADMIN)

    assert [i["code"] for i in (await api.http.get(DESK, headers=nour)).json()["items"]] == [call]
    assert (await api.http.get(f"{DESK}/{erase}", headers=nour)).status_code == 404
    assert {i["code"] for i in (await api.http.get(DESK, headers=admin)).json()["items"]} == {call, erase}
    r = await api.http.post(f"{DESK}/{erase}/assign", headers=admin, json={"staff_id": nour_id})
    assert r.status_code == 422                                                   # deletion: admins only

    await api.http.post(f"{DESK}/{call}/claim", headers=nour)
    r = await api.http.post(f"{DESK}/{call}/release", headers=nour)
    assert r.json()["status"] == "open" and r.json()["assigned_to"] is None
    staff = (await api.http.get(f"{DESK}/assignees", headers=admin)).json()["staff"]
    assert {s["full_name"] for s in staff} == {"نور حسن", "محمد واصف"}
    assert (await api.http.get(f"{DESK}/assignees", headers=nour)).status_code == 403
    r = await api.http.post(f"{DESK}/{call}/assign", headers=admin, json={"staff_id": nour_id})
    assert r.json()["assigned_to"] == "نور حسن" and r.json()["status"] == "assigned"
    counts = (await api.http.get(f"{DESK}/counts", headers=nour)).json()
    assert counts == {"waiting": 0, "mine": 1, "team": 0, "stale": 0}

    async with api.db.session() as s:                    # waiting 3 hours: stale
        await s.execute(update(HandoffTicket).where(HandoffTicket.code == erase)
                        .values(created_at=api.container.clock.now_utc() - timedelta(hours=3)))
        await s.commit()
    assert (await api.http.get(f"{DESK}/counts", headers=admin)).json()["stale"] == 1
