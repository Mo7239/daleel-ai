"""Customer auth: /auth/* (no token needed) and /me/* (the customer's own account)."""
from __future__ import annotations

from http import HTTPStatus

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from daleel.api.container import Container
from daleel.api.cookies import CUSTOMER_COOKIE, clear_refresh_cookie, require_our_origin, set_refresh_cookie
from daleel.api.deps import CallerDep, Captcha, ContainerDep, CustomerDep
from daleel.api.errors import error_body
from daleel.api.schemas import (
    AccessOut,
    CodeIn,
    CodeSentOut,
    ContactIn,
    CustomerOut,
    DeviceOut,
    EndedOut,
    ForgotIn,
    LoginIn,
    RegisterIn,
    ResetIn,
    SignedInOut,
)
from daleel.auth.customers import Registration, SignedIn
from daleel.auth.sessions import RefreshRetry
from daleel.auth.tokens import Audience
from daleel.core.errors import Unauthorized
from daleel.domain.enums import RevokeReason, SessionSubject

router = APIRouter(tags=["customer auth"])


def _signed_in(response: Response, done: SignedIn, c: Container) -> SignedInOut:
    set_refresh_cookie(response, CUSTOMER_COOKIE, done.session.refresh_token, done.session.refresh_expires_at,
                       c.settings.api.cookie_secure)
    access = AccessOut.of(done.session)
    return SignedInOut(**access.model_dump(), customer=CustomerOut.of(done.customer))


@router.post("/auth/register", status_code=HTTPStatus.ACCEPTED, dependencies=[Captcha])
async def register(body: RegisterIn, c: ContainerDep,
                   caller: CallerDep) -> CodeSentOut:
    form = Registration(body.full_name, body.email, body.phone, body.password, body.marketing_opt_in)
    return CodeSentOut.of(await c.customers.register(form, caller.ip))


@router.post("/auth/verify")
async def verify(body: CodeIn, response: Response, c: ContainerDep,
                 caller: CallerDep) -> SignedInOut:
    done = await c.customers.confirm_signup(body.kind, body.contact, body.code, caller.user_agent, caller.ip)
    return _signed_in(response, done, c)


@router.post("/auth/otp/resend", status_code=HTTPStatus.ACCEPTED, dependencies=[Captcha])
async def resend(body: ContactIn, c: ContainerDep,
                 caller: CallerDep) -> CodeSentOut:
    return CodeSentOut.of(await c.customers.resend_signup(body.kind, body.contact, caller.ip))


@router.post("/auth/login", dependencies=[Captcha])
async def login(body: LoginIn, response: Response, c: ContainerDep,
                caller: CallerDep) -> SignedInOut:
    done = await c.customers.sign_in(body.identifier, body.password, caller.user_agent, caller.ip)
    return _signed_in(response, done, c)


@router.post("/auth/refresh", response_model=AccessOut)
async def refresh(request: Request, c: ContainerDep) -> Response:
    require_our_origin(request, c.settings.api.allowed_origins)
    token = request.cookies.get(CUSTOMER_COOKIE.name)
    try:
        if not token:
            raise Unauthorized(reason="no refresh cookie")
        session = await c.sessions.refresh(token, Audience.WEB)
    except RefreshRetry:
        raise                                             # keep the cookie: the other tab already has the new one
    except Unauthorized as exc:                           # ended for good: drop the dead cookie too
        dead = JSONResponse(error_body(exc.code, exc.message_ar), status_code=exc.http_status)
        clear_refresh_cookie(dead, CUSTOMER_COOKIE, c.settings.api.cookie_secure)
        return dead
    ok = JSONResponse(AccessOut.of(session).model_dump(mode="json"))
    set_refresh_cookie(ok, CUSTOMER_COOKIE, session.refresh_token, session.refresh_expires_at,
                       c.settings.api.cookie_secure)
    return ok


@router.post("/auth/logout", status_code=HTTPStatus.NO_CONTENT)
async def logout(request: Request, response: Response, c: ContainerDep) -> None:
    require_our_origin(request, c.settings.api.allowed_origins)
    token = request.cookies.get(CUSTOMER_COOKIE.name)
    if token:
        await c.sessions.logout(token)
    clear_refresh_cookie(response, CUSTOMER_COOKIE, c.settings.api.cookie_secure)


@router.post("/auth/password/forgot", status_code=HTTPStatus.ACCEPTED, dependencies=[Captcha])
async def forgot(body: ForgotIn, c: ContainerDep,
                 caller: CallerDep) -> CodeSentOut:
    return CodeSentOut.of(await c.customers.forgot_password(body.identifier, caller.ip))


@router.post("/auth/password/reset")
async def reset(body: ResetIn, response: Response, c: ContainerDep,
                caller: CallerDep) -> SignedInOut:
    done = await c.customers.reset_password(body.identifier, body.code, body.new_password, caller.user_agent,
                                            caller.ip)
    return _signed_in(response, done, c)


# ---------------------------------------------------------------- the customer's own account
@router.get("/me")
async def me(who: CustomerDep, c: ContainerDep) -> CustomerOut:
    return CustomerOut.of(await c.customers.me(who.subject_id))


@router.post("/me/contacts/verify-start", status_code=HTTPStatus.ACCEPTED)
async def contact_start(body: ContactIn, who: CustomerDep,
                        c: ContainerDep, caller: CallerDep) -> CodeSentOut:
    return CodeSentOut.of(await c.customers.start_contact(who, body.kind, body.contact, caller.ip))


@router.post("/me/contacts/verify-confirm")
async def contact_confirm(body: CodeIn, who: CustomerDep,
                          c: ContainerDep) -> CustomerOut:
    return CustomerOut.of(await c.customers.confirm_contact(who, body.kind, body.contact, body.code))


@router.get("/me/sessions")
async def my_devices(who: CustomerDep,
                     c: ContainerDep) -> list[DeviceOut]:
    return [DeviceOut.of(v) for v in await c.sessions.active(who)]


@router.post("/me/sessions/logout-others")
async def logout_others(who: CustomerDep,
                        c: ContainerDep) -> EndedOut:
    ended = await c.sessions.revoke_all(SessionSubject.CUSTOMER, who.subject_id, RevokeReason.LOGOUT_ALL,
                                        keep=who.session_id)
    return EndedOut(ended=ended)