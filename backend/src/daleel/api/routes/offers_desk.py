"""The team dashboard's "العروض" (/staff/offers) and the two links inside an offer email (/offers/...).
services/offer_desk.py has the rules.

    GET    /staff/offers                       ?tab=live|pending|done&page=
    GET    /staff/offers/plans                 the active payment plans (the "نظام سداد" kind)
    GET    /staff/offers/counts                offers waiting for an admin (the admins' badge)
    POST   /staff/offers/preview               the full review: units, prices, every recipient, the email itself
    POST   /staff/offers                       send it (staff: to the admins; admin: out now, after `confirmed`)
    GET    /staff/offers/{code}                one offer with its delivery numbers
    POST   /staff/offers/{code}/approve        an admin (then it is sent, after the response)
    POST   /staff/offers/{code}/reject         an admin, with a note
    POST   /staff/offers/{code}/cancel         whoever prepared it, while it waits
    POST   /staff/offers/{code}/stop           an admin ends a live offer early

    GET    /offers/c/{token}?u=A-019           a link in the email: counted, then the unit's page
    GET    /offers/unsubscribe/{token}         the stop-offers page asks who it is
    POST   /offers/unsubscribe/{token}         …and stops them (a POST: mail scanners only follow links)
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Path, Query, status
from fastapi.responses import RedirectResponse

from daleel.api.deps import ActiveStaffDep, AdminDep, ContainerDep
from daleel.services.offer_desk import NoteIn, OfferDraft, OfferOut, OfferReview, OffersOut, OffersTab

router = APIRouter(prefix="/staff/offers", tags=["staff offers"])
public = APIRouter(prefix="/offers", tags=["offers"])

Code = Annotated[str, Path(min_length=4, max_length=12)]
Token = Annotated[str, Path(min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")]


@router.get("")
async def offers(who: ActiveStaffDep, c: ContainerDep, tab: OffersTab = "live",
                 page: Annotated[int, Query(ge=1, le=1000)] = 1) -> OffersOut:
    return await c.offer_desk.offers(who, tab, page)


@router.get("/plans")
async def plans(who: ActiveStaffDep, c: ContainerDep) -> list[dict[str, str]]:
    return await c.offer_desk.plans()


@router.get("/counts")
async def counts(who: ActiveStaffDep, c: ContainerDep) -> dict[str, int]:
    return {"pending": await c.offer_desk.pending_count()}


@router.post("/preview")
async def preview(body: OfferDraft, who: ActiveStaffDep, c: ContainerDep) -> OfferReview:
    return await c.offer_desk.preview(who, body)


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit(body: OfferDraft, who: ActiveStaffDep, c: ContainerDep, tasks: BackgroundTasks) -> OfferOut:
    out = await c.offer_desk.submit(who, body)
    if out.status.value == "live":
        tasks.add_task(c.offer_desk.send, out.code)
    return out


@router.get("/{code}")
async def offer(code: Code, who: ActiveStaffDep, c: ContainerDep) -> OfferOut:
    return await c.offer_desk.offer(who, code)


@router.post("/{code}/approve")
async def approve(code: Code, who: AdminDep, c: ContainerDep, tasks: BackgroundTasks) -> OfferOut:
    out = await c.offer_desk.approve(who, code)
    tasks.add_task(c.offer_desk.send, out.code)
    return out


@router.post("/{code}/reject")
async def reject(code: Code, body: NoteIn, who: AdminDep, c: ContainerDep) -> OfferOut:
    return await c.offer_desk.reject(who, code, body.note)


@router.post("/{code}/cancel")
async def cancel(code: Code, who: ActiveStaffDep, c: ContainerDep) -> OfferOut:
    return await c.offer_desk.cancel(who, code)


@router.post("/{code}/stop")
async def stop(code: Code, who: AdminDep, c: ContainerDep) -> OfferOut:
    return await c.offer_desk.stop(who, code)


@public.get("/c/{token}")
async def click(token: Token, c: ContainerDep, u: Annotated[str | None, Query(max_length=10)] = None
                ) -> RedirectResponse:
    return RedirectResponse(await c.offer_desk.click(token, u), status_code=status.HTTP_302_FOUND)


@public.get("/unsubscribe/{token}")
async def unsubscribe_info(token: Token, c: ContainerDep) -> dict[str, Any]:
    return await c.offer_desk.unsubscribe_info(token)


@public.post("/unsubscribe/{token}")
async def unsubscribe(token: Token, c: ContainerDep) -> dict[str, Any]:
    return await c.offer_desk.unsubscribe(token)
