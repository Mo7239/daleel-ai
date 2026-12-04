"""The admin's "امسح بيانات العميل" over HTTP: the preview (what goes, what upcoming viewing is cancelled, their open
deletion request), admins only, the mobile typed to confirm, then everything personal gone in one go — chats,
favorites, browsing, notes, reminders, every device — while the requests and viewings stay as "عميل محذوف" for the
team's numbers; the deletion request closed as done, one fixed email. Real MySQL + Redis."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from daleel.db.models import (
    Activity,
    Booking,
    Conversation,
    Customer,
    Favorite,
    HandoffTicket,
    InteractionEvent,
    Message,
    Reminder,
)
from daleel.domain.enums import BookingStatus, InteractionKind, MessageRole, TicketOutcome, TicketStatus
from daleel.services.data_eraser import ERASED_NAME, ERASED_TICKET_SUMMARY
from daleel.services.leads import ProjectDirectory, ensure_lead
from tests.integration.api.test_bookings_api import Api, free_slots
from tests.integration.api.test_customers_desk_api import rep

CUSTOMERS = "/api/v1/staff/customers"


async def test_erase_a_customer_on_their_request(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)

    # what Salma left behind: a favorite, an upcoming viewing, a chat, a team note, a reminder, her deletion request
    assert (await api.http.put("/api/v1/me/favorites/A-019", headers=salma)).status_code in (200, 204)
    slot = free_slots(await api.calendar("A-019", salma))[0]
    assert (await api.book("A-019", slot["starts_at"], salma)).status_code == 201
    request = (await api.http.post("/api/v1/me/deletion", headers=salma)).json()
    await api.http.post(f"{CUSTOMERS}/{salma_id}/notes", headers=nour, json={"body": "بتقارن بمشروع تاني"})
    due = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    await api.http.post("/api/v1/staff/reminders", headers=nour,
                        json={"due_at": due, "note": "كلم سلمى", "customer_id": str(salma_id)})
    project_id = await ProjectDirectory(api.db, api.container.settings.app.project_code).project_id()
    lead_id = await ensure_lead(api.db, salma_id, project_id)
    async with api.db.session() as s:
        chat = Conversation(lead_id=lead_id, thread_id=uuid.uuid4().hex)
        s.add(chat)
        await s.flush()
        s.add(Message(conversation_id=chat.id, role=MessageRole.CUSTOMER, content="أنا سلمى ورقمي 0101...",
                      created_at=datetime.now(UTC)))
        s.add(InteractionEvent(customer_id=salma_id, kind=next(iter(InteractionKind)),
                               occurred_at=datetime.now(UTC)))
        await s.commit()

    erase = f"{CUSTOMERS}/{salma_id}/erase"
    assert (await api.http.get(erase, headers=nour)).status_code == 403                  # admins only
    preview = (await api.http.get(erase, headers=admin)).json()
    assert preview["phone"] == "01012345601" and preview["confirm_with"] == "phone"
    assert preview["request_code"] == request["code"] and preview["open_requests"] == 1
    assert [v["unit_code"] for v in preview["viewings"]] == ["A-019"]
    assert preview["chats"] == 1 and preview["favorites"] == 1 and preview["email_goes"] is True

    wrong = await api.http.post(erase, headers=admin, json={"confirm": "01099999999"})
    assert wrong.status_code == 422
    r = await api.http.post(erase, headers=admin, json={"confirm": "010 1234 5601"})     # spaces don't matter
    assert r.status_code == 204, r.text

    async with api.db.session() as s:
        c = await s.get(Customer, salma_id)
        assert c is not None and c.full_name == ERASED_NAME and c.phone_e164 is None and c.deleted_at is not None
        assert c.verified_email is None and c.marketing_email is False
        for model, where in ((Favorite, Favorite.customer_id == salma_id),
                             (Conversation, Conversation.lead_id == lead_id),
                             (Message, Message.conversation_id == chat.id), (Activity, Activity.lead_id == lead_id),
                             (InteractionEvent, InteractionEvent.customer_id == salma_id),
                             (Reminder, Reminder.lead_id == lead_id)):
            assert await s.scalar(select(func.count()).select_from(model).where(where)) == 0, model
        booking = await s.scalar(select(Booking).where(Booking.lead_id == lead_id))
        assert booking is not None and booking.status is BookingStatus.CANCELLED          # kept, cancelled
        ticket = await s.scalar(select(HandoffTicket).where(HandoffTicket.code == request["code"]))
        assert ticket is not None and ticket.status is TicketStatus.RESOLVED
        assert ticket.outcome is TicketOutcome.AGREED
        assert ticket.summary_ar == ERASED_TICKET_SUMMARY

    assert (await api.http.get("/api/v1/me", headers=salma)).status_code == 401           # signed out everywhere
    req = (await api.http.get(f"/api/v1/staff/requests/{request['code']}", headers=admin)).json()
    assert req["customer"]["full_name"] == ERASED_NAME and req["customer"]["email"] is None
    note = await api.http.post(f"/api/v1/staff/requests/{request['code']}/notes", headers=admin,
                               json={"body": "اتصلت بيه"})
    assert note.status_code == 409                                                       # nothing new about them
    assert (await api.http.get(f"{CUSTOMERS}/{salma_id}", headers=nour)).status_code == 404
    assert (await api.http.get(erase, headers=admin)).status_code == 404                  # can't be erased twice
    sent = [(to.value, kind) for to, _, kind in api.mail.sent if kind == "data_erased"]
    assert sent == [("u1@example.com", "data_erased")]
    found = (await api.http.get(CUSTOMERS, params={"q": "سلمى"}, headers=nour)).json()
    assert all(row["id"] != str(salma_id) for row in found["rows"])
