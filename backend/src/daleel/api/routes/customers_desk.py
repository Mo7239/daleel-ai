"""The team dashboard's "العملاء" and "تذكيراتي" (services/customers_desk.py and services/reminders.py have the rules).

    GET    /staff/customers?q=&view=all|mine|hot|due_today&stage=&page=     the list
    GET    /staff/customers/assignees                                      who can own a customer
    GET    /staff/customers/{id}                                           one customer (written to the audit log)
    GET    /staff/customers/{id}/chats/{chat_id}                           one chat with Daleel, whole
    POST   /staff/customers/{id}/stage                                     {"stage", "reason"} (won/lost need one)
    POST   /staff/customers/{id}/owner                                     {"staff_id": id | null}
    POST   /staff/customers/{id}/notes                                     a team note
    GET    /staff/customers/{id}/availability/{unit_code}                  the booking calendar, for them
    POST   /staff/customers/{id}/bookings                                  book a viewing for them
    GET    /staff/customers/{id}/erase                                     admins: what erasing them deletes
    POST   /staff/customers/{id}/erase                                     admins: {"confirm": their mobile} → gone

    GET    /staff/reminders/agenda                                         late · today · the next 7 days
    GET    /staff/reminders?month=2026-11-01                               the calendar
    POST   /staff/reminders                                                {"due_at", "note", "customer_id"?}
    POST   /staff/reminders/{id}/postpone                                  {"due_at"} — as many times as needed
    POST   /staff/reminders/{id}/done | /drop
"""
from __future__ import annotations

import uuid
from datetime import date
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Path, Query, Request

from daleel.api.deps import ActiveStaffDep, AdminDep, ContainerDep
from daleel.domain.enums import LeadStage
from daleel.services.customers_desk import (
    BookIn,
    ChatOut,
    CustomerOut,
    CustomersOut,
    NoteIn,
    OwnerIn,
    StageIn,
    View,
)
from daleel.services.data_eraser import EraseIn, ErasePreview
from daleel.services.reminders import AgendaOut, MonthOut, PostponeIn, ReminderIn, ReminderOut
from daleel.services.request_desk import AssigneesOut
from daleel.services.viewings import Availability, BookingReply

customers = APIRouter(prefix="/staff/customers", tags=["staff customers"])
reminders = APIRouter(prefix="/staff/reminders", tags=["staff reminders"])

Unit = Annotated[str, Path(min_length=1, max_length=20)]


@customers.get("")
async def search(who: ActiveStaffDep, c: ContainerDep, q: Annotated[str, Query(max_length=80)] = "",
                 view: View = "all", stage: LeadStage | None = None,
                 page: Annotated[int, Query(ge=1, le=1000)] = 1) -> CustomersOut:
    return await c.customers_desk.search(who, q=q, view=view, stage=stage, page=page)


@customers.get("/assignees")
async def assignees(who: ActiveStaffDep, c: ContainerDep) -> AssigneesOut:
    return await c.requests_desk.team_members()


@customers.get("/{customer_id}")
async def detail(customer_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep) -> CustomerOut:
    return await c.customers_desk.detail(who, customer_id)


@customers.get("/{customer_id}/erase")
async def erase_preview(customer_id: uuid.UUID, who: AdminDep, c: ContainerDep) -> ErasePreview:
    return await c.data_eraser.preview(customer_id)


@customers.post("/{customer_id}/erase", status_code=HTTPStatus.NO_CONTENT)
async def erase(customer_id: uuid.UUID, body: EraseIn, who: AdminDep, c: ContainerDep, request: Request,
                tasks: BackgroundTasks) -> None:
    done = await c.data_eraser.erase(who, customer_id, body.confirm)
    if done.conversations:                                         # files first: they never depend on Redis
        tasks.add_task(c.voice.forget, done.conversations)
    chat = getattr(request.app.state, "chat", None)                 # None when the agent isn't running
    if chat is not None and done.threads:
        tasks.add_task(chat.forget, done.threads)
    tasks.add_task(c.data_eraser.confirm_by_email, done.email)


@customers.get("/{customer_id}/chats/{chat_id}")
async def chat(customer_id: uuid.UUID, chat_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep) -> ChatOut:
    return await c.customers_desk.chat(who, customer_id, chat_id)


@customers.post("/{customer_id}/stage")
async def set_stage(customer_id: uuid.UUID, body: StageIn, who: ActiveStaffDep, c: ContainerDep) -> CustomerOut:
    return await c.customers_desk.set_stage(who, customer_id, body)


@customers.post("/{customer_id}/owner")
async def set_owner(customer_id: uuid.UUID, body: OwnerIn, who: ActiveStaffDep, c: ContainerDep) -> CustomerOut:
    return await c.customers_desk.set_owner(who, customer_id, body.staff_id)


@customers.post("/{customer_id}/notes")
async def add_note(customer_id: uuid.UUID, body: NoteIn, who: ActiveStaffDep, c: ContainerDep) -> CustomerOut:
    return await c.customers_desk.add_note(who, customer_id, body)


@customers.get("/{customer_id}/availability/{unit_code}")
async def availability(customer_id: uuid.UUID, unit_code: Unit, who: ActiveStaffDep,
                       c: ContainerDep) -> Availability:
    return await c.customers_desk.availability(who, customer_id, unit_code)


@customers.post("/{customer_id}/bookings")
async def book(customer_id: uuid.UUID, body: BookIn, who: ActiveStaffDep, c: ContainerDep) -> BookingReply:
    return await c.customers_desk.book(who, customer_id, body)


# ------------------------------------------------------------------------------------------------ reminders
@reminders.get("/agenda")
async def agenda(who: ActiveStaffDep, c: ContainerDep) -> AgendaOut:
    return await c.reminders.agenda(who)


@reminders.get("")
async def month(who: ActiveStaffDep, c: ContainerDep, month: date) -> MonthOut:
    return await c.reminders.month(who, month)


@reminders.post("", status_code=HTTPStatus.CREATED)
async def add(body: ReminderIn, who: ActiveStaffDep, c: ContainerDep) -> ReminderOut:
    return await c.reminders.add(who, body)


@reminders.post("/{reminder_id}/postpone")
async def postpone(reminder_id: uuid.UUID, body: PostponeIn, who: ActiveStaffDep, c: ContainerDep) -> ReminderOut:
    return await c.reminders.postpone(who, reminder_id, body.due_at)


@reminders.post("/{reminder_id}/done")
async def done(reminder_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep) -> ReminderOut:
    return await c.reminders.close(who, reminder_id, done=True)


@reminders.post("/{reminder_id}/drop")
async def drop(reminder_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep) -> ReminderOut:
    return await c.reminders.close(who, reminder_id, done=False)
