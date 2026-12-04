"""الدعم الفني (batch S1; services/support.py has the rules): a plain chat between a customer and the team.

customer (signed in):
    GET    /support?after=<id>                    their chat (only the newer messages with `after`; the page polls)
    POST   /support/messages                      a message to the team
    GET    /support/unread                        the team's replies they haven't seen (the dot in the header)
team (staff and admins, temporary password changed):
    GET    /staff/support?tab=waiting|answered|closed   the inbox, and the numbers on the tabs
    GET    /staff/support/count                   threads waiting for the team (the menu badge)
    GET    /staff/support/{id}?after=<id>         one chat (opening it = the team read it)
    POST   /staff/support/{id}/messages           a reply {body, seen_id, force} — 409 someone_replied when another
                                                  team member replied after seen_id (force: send it anyway)
    POST   /staff/support/{id}/typing             "بيكتب…" for the next few seconds
    POST   /staff/support/{id}/close              solved (the customer writing again opens it)
"""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Query, Response

from daleel.api.deps import ActiveStaffDep, ContainerDep, CustomerDep
from daleel.services.support import (
    CustomerLine,
    CustomerSupportOut,
    InboxOut,
    ReplyIn,
    StaffLine,
    SupportIn,
    Tab,
    ThreadOut,
    UnreadOut,
)

customer = APIRouter(prefix="/support", tags=["support"])
staff = APIRouter(prefix="/staff/support", tags=["staff support"])

After = Annotated[int | None, Query(ge=0)]


@customer.get("")
async def my_chat(who: CustomerDep, c: ContainerDep, after: After = None) -> CustomerSupportOut:
    return await c.support.view(who.subject_id, after)


@customer.post("/messages", status_code=201)
async def write(body: SupportIn, who: CustomerDep, c: ContainerDep) -> CustomerLine:
    return await c.support.send(who.subject_id, body)


@customer.get("/unread")
async def unread(who: CustomerDep, c: ContainerDep) -> UnreadOut:
    return await c.support.unread(who.subject_id)


@staff.get("")
async def inbox(who: ActiveStaffDep, c: ContainerDep, tab: Tab = "waiting") -> InboxOut:
    return await c.support_desk.inbox(tab)


@staff.get("/count")
async def count(who: ActiveStaffDep, c: ContainerDep) -> dict[str, int]:
    return {"waiting": await c.support_desk.waiting()}


@staff.get("/{thread_id}")
async def thread(thread_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep, after: After = None) -> ThreadOut:
    return await c.support_desk.thread(who, thread_id, after)


@staff.post("/{thread_id}/messages", status_code=201)
async def reply(thread_id: uuid.UUID, body: ReplyIn, who: ActiveStaffDep, c: ContainerDep,
                tasks: BackgroundTasks) -> StaffLine:
    line, tell = await c.support_desk.reply(who, thread_id, body)
    if tell:
        tasks.add_task(c.support_desk.notify, tell)
    return line


@staff.post("/{thread_id}/typing", status_code=204)
async def typing(thread_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep) -> Response:
    await c.support_desk.typing(who, thread_id)
    return Response(status_code=204)


@staff.post("/{thread_id}/close")
async def close(thread_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep) -> ThreadOut:
    return await c.support_desk.close(who, thread_id)
