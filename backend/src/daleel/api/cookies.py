"""The cookies: the refresh token (customers, staff) and the guest key.

The refresh-token cookie: httpOnly (JavaScript can't read it), Secure, SameSite=Lax, and sent ONLY to the auth
endpoints that need it (its `path`). Customers and staff have separate cookies with separate paths.

CSRF: a cookie is sent automatically, so the two endpoints that act on it (refresh, logout) also require an
`Origin` header from our own site. SameSite=Lax already blocks cross-site POSTs; the Origin check is the second lock.

The guest cookie names a visitor who sent their one chat message before signing up (services/guests.py): httpOnly,
sent only to /chat/*, 7 days. The guest endpoints that use it check the Origin too.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from fastapi import Request, Response

from daleel.core.errors import Forbidden

API_PREFIX = "/api/v1"


@dataclass(frozen=True, slots=True)
class CookieSpec:
    name: str
    path: str


CUSTOMER_COOKIE = CookieSpec("daleel_rt", f"{API_PREFIX}/auth")
STAFF_COOKIE = CookieSpec("daleel_staff_rt", f"{API_PREFIX}/staff/auth")
GUEST_COOKIE = CookieSpec("daleel_guest", f"{API_PREFIX}/chat")


def set_refresh_cookie(response: Response, spec: CookieSpec, token: str, expires_at: datetime, secure: bool) -> None:
    response.set_cookie(spec.name, token, expires=expires_at, path=spec.path, secure=secure, httponly=True,
                        samesite="lax")


def clear_refresh_cookie(response: Response, spec: CookieSpec, secure: bool) -> None:
    response.delete_cookie(spec.name, path=spec.path, secure=secure, httponly=True, samesite="lax")


def require_our_origin(request: Request, allowed: list[str]) -> None:
    if request.headers.get("origin") not in allowed:
        raise Forbidden("الطلب ده لازم ييجي من موقع دليل.", reason="origin check failed")
