"""Dependencies the routes declare: the container, who is calling (from the Bearer token — never the body), and
the request's IP / browser for sessions and limits."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from daleel.api.container import Container
from daleel.api.middleware import client_ip
from daleel.auth.sessions import Principal
from daleel.auth.tokens import Audience
from daleel.core.errors import Forbidden, Unauthorized
from daleel.core.logging import bind_context
from daleel.domain.enums import StaffRole


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


@dataclass(frozen=True, slots=True)
class Caller:
    """Where a request comes from (for sessions' device list and the per-IP limits)."""
    ip: str | None
    user_agent: str | None


ContainerDep = Annotated[Container, Depends(get_container)]


def get_caller(request: Request, c: ContainerDep) -> Caller:
    return Caller(client_ip(request, c.settings.api.trust_proxy), request.headers.get("user-agent"))


CAPTCHA_HEADER = "X-Captcha-Token"


async def require_captcha(request: Request, c: ContainerDep) -> None:
    """On every endpoint that sends a code or checks a password (declared in the route's `dependencies`)."""
    await c.captcha.verify(request.headers.get(CAPTCHA_HEADER), client_ip(request, c.settings.api.trust_proxy))


def _bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise Unauthorized(reason="no bearer token")
    return token


async def current_customer(request: Request, c: ContainerDep) -> Principal:
    principal = await c.sessions.authenticate(_bearer(request), Audience.WEB)
    bind_context(customer_id=str(principal.subject_id))
    return principal


async def optional_customer(request: Request, c: ContainerDep) -> Principal | None:
    """Public pages that are better signed in (the units page's "الأنسب ليك", the home rows): None for a visitor
    (no token). A token that is sent must be valid — 401 then, so the page refreshes it instead of silently
    getting the visitor's version."""
    if not request.headers.get("authorization"):
        return None
    return await current_customer(request, c)


async def current_staff(request: Request, c: ContainerDep) -> Principal:
    """Any signed-in staff member — including one who still has to change a temporary password."""
    principal = await c.sessions.authenticate(_bearer(request), Audience.STAFF)
    bind_context(staff_id=str(principal.subject_id))
    return principal


async def active_staff(principal: Annotated[Principal, Depends(current_staff)]) -> Principal:
    """Staff who may use the dashboards: the temporary password is already changed."""
    if principal.must_change_password:
        raise PasswordChangeRequired()
    return principal


async def admin(principal: Annotated[Principal, Depends(active_staff)]) -> Principal:
    """An admin (the temporary password already changed). Anyone else: 403."""
    if principal.role is not StaffRole.ADMIN:
        raise Forbidden("الصفحة دي للأدمن بس.")
    return principal


class PasswordChangeRequired(Forbidden):
    code = "password_change_required"
    default_message_ar = "غيّر الباسورد المؤقت الأول."


# the names routes use: `c: ContainerDep`, `who: CustomerDep` ...
CallerDep = Annotated[Caller, Depends(get_caller)]
CustomerDep = Annotated[Principal, Depends(current_customer)]
OptionalCustomerDep = Annotated[Principal | None, Depends(optional_customer)]
StaffDep = Annotated[Principal, Depends(current_staff)]
ActiveStaffDep = Annotated[Principal, Depends(active_staff)]
AdminDep = Annotated[Principal, Depends(admin)]
Captcha = Depends(require_captcha)            # usage: @router.post(..., dependencies=[Captcha])
