"""Staff auth: /staff/auth/* and /staff/me. Separate cookie, separate token audience from the customer site."""
from __future__ import annotations

from http import HTTPStatus

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from daleel.api.cookies import STAFF_COOKIE, clear_refresh_cookie, require_our_origin, set_refresh_cookie
from daleel.api.deps import CallerDep, Captcha, ContainerDep, StaffDep
from daleel.api.errors import error_body
from daleel.api.schemas import AccessOut, PasswordChangeIn, StaffLoginIn, StaffMeOut, StaffSignedInOut
from daleel.auth.sessions import RefreshRetry
from daleel.auth.tokens import Audience
from daleel.core.errors import Unauthorized
from daleel.services.team import local_phone

router = APIRouter(prefix="/staff", tags=["staff auth"])


@router.post("/auth/login", dependencies=[Captcha])
async def staff_login(body: StaffLoginIn, response: Response, c: ContainerDep,
                      caller: CallerDep) -> StaffSignedInOut:
    done = await c.staff.sign_in(body.phone, body.password, caller.user_agent, caller.ip)
    set_refresh_cookie(response, STAFF_COOKIE, done.session.refresh_token, done.session.refresh_expires_at,
                       c.settings.api.cookie_secure)
    return StaffSignedInOut(**AccessOut.of(done.session).model_dump(), role=done.role, first_name=done.first_name,
                            must_change_password=done.must_change_password)


@router.post("/auth/refresh", response_model=AccessOut)
async def staff_refresh(request: Request, c: ContainerDep) -> Response:
    require_our_origin(request, c.settings.api.allowed_origins)
    token = request.cookies.get(STAFF_COOKIE.name)
    try:
        if not token:
            raise Unauthorized(reason="no refresh cookie")
        session = await c.sessions.refresh(token, Audience.STAFF)
    except RefreshRetry:
        raise
    except Unauthorized as exc:
        dead = JSONResponse(error_body(exc.code, exc.message_ar), status_code=exc.http_status)
        clear_refresh_cookie(dead, STAFF_COOKIE, c.settings.api.cookie_secure)
        return dead
    ok = JSONResponse(AccessOut.of(session).model_dump(mode="json"))
    set_refresh_cookie(ok, STAFF_COOKIE, session.refresh_token, session.refresh_expires_at,
                       c.settings.api.cookie_secure)
    return ok


@router.post("/auth/logout", status_code=HTTPStatus.NO_CONTENT)
async def staff_logout(request: Request, response: Response, c: ContainerDep) -> None:
    require_our_origin(request, c.settings.api.allowed_origins)
    token = request.cookies.get(STAFF_COOKIE.name)
    if token:
        await c.sessions.logout(token)
    clear_refresh_cookie(response, STAFF_COOKIE, c.settings.api.cookie_secure)


@router.post("/auth/password", status_code=HTTPStatus.NO_CONTENT)
async def staff_change_password(body: PasswordChangeIn, who: StaffDep,
                                c: ContainerDep) -> None:
    await c.staff.change_password(who, body.current_password, body.new_password)


@router.get("/me")
async def staff_me(who: StaffDep, c: ContainerDep) -> StaffMeOut:
    me = await c.staff.profile(who.subject_id)
    return StaffMeOut(id=who.subject_id, full_name=me.full_name, phone=local_phone(me.phone), role=me.role,
                      must_change_password=me.must_change_password)
