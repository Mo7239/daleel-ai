"""The customer's own pages (a signed-in customer; who comes from the token, never the body or the path).

    GET    /me/viewings                     حجوزاتي: the coming viewings and the past ones
    POST   /me/viewings/{code}/cancel       cancel one (until 2 hours before it) → the "اتلغت" email after the answer
    POST   /me/viewings/{code}/reschedule   move one to another time (same answer as POST /bookings) → the email
    GET    /me/favorites                    المفضلة: the cards, newest first (sold ones too)
    GET    /me/favorites/codes              the codes only: the site fills the hearts with them
    PUT    /me/favorites/{code}             add (twice is fine) → the codes
    DELETE /me/favorites/{code}             remove (twice is fine) → the codes
    GET    /me/requests                     طلباتي: requests to the sales team and what's happening with them
    POST   /me/requests/{code}/cancel       withdraw one nobody picked up yet
    GET    /me/account                      بياناتي: the account + an open data-deletion request, if any
    PATCH  /me/profile                      the name and / or the mobile number (saved unverified)
    POST   /me/password                     change it (needs the current one) → the other devices are signed out
    PATCH  /me/marketing                    the marketing-email switch
    POST   /me/deletion                     ask القسم المختص to delete the data (a request, never on the spot)
    POST   /me/events                       what the page saw and did (impressions, clicks, dwell, filters ...)
(The devices list and changing the email with a code are in routes/auth.py: /me/sessions, /me/contacts/*.)

Someone else's booking or request answers 404, exactly like a made-up code.
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Path
from pydantic import BaseModel, Field

from daleel.api.deps import ContainerDep, CustomerDep
from daleel.api.schemas import CustomerOut, EndedOut
from daleel.services.events import EventsIn, EventsOut
from daleel.services.favorites import FavoriteCodesOut, FavoritesOut
from daleel.services.my_account import DeletionOut, MarketingOut
from daleel.services.my_requests import CancelRequestOut, MyRequestsOut
from daleel.services.my_viewings import ChangeReply, MyViewingsOut
from daleel.services.viewings import BookingReply

router = APIRouter(prefix="/me", tags=["me"])

Code = Annotated[str, Path(min_length=3, max_length=20, pattern=r"^[A-Za-z0-9-]+$")]


class RescheduleIn(BaseModel):
    """Input: the new time, as the calendar sent it, and the request's one-time key."""
    starts_at: datetime
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class AccountOut(BaseModel):
    """Output: GET /me/account."""
    customer: CustomerOut
    deletion: DeletionOut | None          # an open request to delete the data


class ProfileIn(BaseModel):
    """Input: what changes (a missing field stays as it is)."""
    full_name: str | None = Field(None, max_length=80)
    phone: str | None = Field(None, max_length=32)


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(max_length=128)


class MarketingIn(BaseModel):
    email: bool


# ------------------------------------------------------------------------------------------------ viewings
@router.get("/viewings")
async def my_viewings(c: ContainerDep, who: CustomerDep) -> MyViewingsOut:
    return await c.my_viewings.page(who.subject_id)


@router.post("/viewings/{code}/cancel")
async def cancel_viewing(code: Code, c: ContainerDep, who: CustomerDep, tasks: BackgroundTasks) -> ChangeReply:
    reply = await c.my_viewings.cancel(who.subject_id, code)
    tasks.add_task(c.my_viewings.send_cancelled, who.subject_id, reply.viewing)
    return reply


@router.post("/viewings/{code}/reschedule")
async def reschedule_viewing(code: Code, body: RescheduleIn, c: ContainerDep, who: CustomerDep,
                             tasks: BackgroundTasks) -> BookingReply:
    old_when = await c.my_viewings.when_of(who.subject_id, code)
    reply = await c.my_viewings.reschedule(who.subject_id, code, body.starts_at, body.idempotency_key)
    if reply.booked and not reply.replayed and reply.viewing is not None and old_when is not None:
        tasks.add_task(c.my_viewings.send_moved, who.subject_id, reply.viewing, old_when)
    return reply


# ------------------------------------------------------------------------------------------------ favorites
@router.get("/favorites")
async def favorites(c: ContainerDep, who: CustomerDep) -> FavoritesOut:
    return await c.favorites.page(who.subject_id)


@router.get("/favorites/codes")
async def favorite_codes(c: ContainerDep, who: CustomerDep) -> FavoriteCodesOut:
    return FavoriteCodesOut(codes=await c.favorites.codes(who.subject_id))


@router.put("/favorites/{code}")
async def add_favorite(code: Code, c: ContainerDep, who: CustomerDep) -> FavoriteCodesOut:
    return FavoriteCodesOut(codes=await c.favorites.add(who.subject_id, code))


@router.delete("/favorites/{code}")
async def remove_favorite(code: Code, c: ContainerDep, who: CustomerDep) -> FavoriteCodesOut:
    return FavoriteCodesOut(codes=await c.favorites.remove(who.subject_id, code))


# ------------------------------------------------------------------------------------------------ requests
@router.get("/requests")
async def my_requests(c: ContainerDep, who: CustomerDep) -> MyRequestsOut:
    return await c.my_requests.page(who.subject_id)


@router.post("/requests/{code}/cancel")
async def cancel_request(code: Code, c: ContainerDep, who: CustomerDep) -> CancelRequestOut:
    return await c.my_requests.cancel(who.subject_id, code)


# ------------------------------------------------------------------------------------------------ account
@router.get("/account")
async def my_account(c: ContainerDep, who: CustomerDep) -> AccountOut:
    return AccountOut(customer=CustomerOut.of(await c.customers.me(who.subject_id)),
                      deletion=await c.my_account.open_deletion(who.subject_id))


@router.patch("/profile")
async def update_profile(body: ProfileIn, c: ContainerDep, who: CustomerDep) -> CustomerOut:
    return CustomerOut.of(await c.customers.update_profile(who.subject_id, full_name=body.full_name,
                                                           phone=body.phone))


@router.post("/password")
async def change_password(body: PasswordIn, c: ContainerDep, who: CustomerDep) -> EndedOut:
    return EndedOut(ended=await c.customers.change_password(who, body.current_password, body.new_password))


@router.patch("/marketing")
async def marketing(body: MarketingIn, c: ContainerDep, who: CustomerDep) -> MarketingOut:
    return await c.my_account.set_marketing_email(who.subject_id, body.email)


@router.post("/deletion")
async def request_deletion(c: ContainerDep, who: CustomerDep) -> DeletionOut:
    return await c.my_account.request_deletion(who.subject_id)


# ------------------------------------------------------------------------------------------------ events
@router.post("/events")
async def record_events(body: EventsIn, c: ContainerDep, who: CustomerDep) -> EventsOut:
    return EventsOut(recorded=await c.events.record(who.subject_id, body.events))
