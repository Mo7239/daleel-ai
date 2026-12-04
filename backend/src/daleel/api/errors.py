"""One error shape for every endpoint: {"error": {"code", "message_ar", ...}} — the frontend shows message_ar.

Domain errors carry their own status and Arabic message; a few safe details travel with them (seconds to wait,
tries left). Validation errors name the fields only. Anything unexpected is a 500 with a generic message — the
real reason goes to the log with the request id, never to the browser.
"""
from __future__ import annotations

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from daleel.core.errors import DaleelError
from daleel.core.logging import get_logger

log = get_logger(__name__)

_PUBLIC_CONTEXT = ("retry_after_s", "attempts_left")       # the only context keys a client may see


def error_body(code: str, message_ar: str, **extra: Any) -> dict[str, Any]:
    return {"error": {"code": code, "message_ar": message_ar, **extra}}


async def _domain(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DaleelError)
    extra = {k: exc.context[k] for k in _PUBLIC_CONTEXT if k in exc.context}
    headers = {"Retry-After": str(extra["retry_after_s"])} if "retry_after_s" in extra else None
    if exc.http_status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        log.error("request_failed", code=exc.code, **{k: v for k, v in exc.context.items() if k != "detail"})
    return JSONResponse(error_body(exc.code, exc.message_ar, **extra), status_code=exc.http_status, headers=headers)


async def _validation(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors() if len(e["loc"]) > 1})
    return JSONResponse(error_body("validation_failed", "البيانات اللي اتبعتت مش مظبوطة.", fields=fields),
                        status_code=HTTPStatus.UNPROCESSABLE_ENTITY)


async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled_error", error=type(exc).__name__)
    return JSONResponse(error_body("internal_error", "حصلت مشكلة مؤقتة، جرب تاني كمان شوية."),
                        status_code=HTTPStatus.INTERNAL_SERVER_ERROR)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DaleelError, _domain)
    app.add_exception_handler(RequestValidationError, _validation)
    app.add_exception_handler(Exception, _unexpected)