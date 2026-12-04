"""Domain error hierarchy.

Services raise these; the API layer maps them to HTTP responses and the MCP layer maps them to tool errors.
Each error carries a stable machine `code` (for the LLM / frontend) and an Arabic message safe to show a customer.
Internal details go in `context` (logged, never shown).
"""
from __future__ import annotations

from http import HTTPStatus
from typing import Any, ClassVar


class DaleelError(Exception):
    code: ClassVar[str] = "internal_error"
    http_status: ClassVar[HTTPStatus] = HTTPStatus.INTERNAL_SERVER_ERROR
    default_message_ar: ClassVar[str] = "حصلت مشكلة مؤقتة، جرب تاني كمان شوية."

    def __init__(self, message_ar: str | None = None, **context: Any) -> None:
        self.message_ar = message_ar or self.default_message_ar
        self.context = context
        super().__init__(f"{self.code}: {self.message_ar}")

    def to_dict(self) -> dict[str, Any]:
        """Public shape (API body / MCP tool error). Never includes `context`."""
        return {"ok": False, "error": self.code, "message_ar": self.message_ar}

    def for_operator(self) -> str:
        """Message + the internal reason, for command-line tools run by staff (never shown to a customer)."""
        detail = ", ".join(f"{k}={v}" for k, v in self.context.items() if k in ("reason", "error", "code"))
        return f"{self.message_ar} ({detail})" if detail else self.message_ar


# ---------------------------------------------------------------- 4xx: the caller can act on these
class ValidationFailed(DaleelError):
    code = "validation_failed"
    http_status = HTTPStatus.UNPROCESSABLE_ENTITY
    default_message_ar = "البيانات اللي اتبعتت مش مظبوطة."


class NotFound(DaleelError):
    code = "not_found"
    http_status = HTTPStatus.NOT_FOUND
    default_message_ar = "مش لاقي الحاجة دي."


class Conflict(DaleelError):
    code = "conflict"
    http_status = HTTPStatus.CONFLICT
    default_message_ar = "العملية دي متعارضة مع حاجة موجودة."


class Unauthorized(DaleelError):
    code = "unauthorized"
    http_status = HTTPStatus.UNAUTHORIZED
    default_message_ar = "لازم تسجل دخول الأول."


class Forbidden(DaleelError):
    code = "forbidden"
    http_status = HTTPStatus.FORBIDDEN
    default_message_ar = "مش مسموحلك تعمل العملية دي."


class RateLimited(DaleelError):
    code = "rate_limited"
    http_status = HTTPStatus.TOO_MANY_REQUESTS
    default_message_ar = "طلبات كتير ورا بعض، استنى لحظة وجرب تاني."


# ---------------------------------------------------------------- business rules (still 4xx: expected outcomes)
class BusinessRuleViolation(DaleelError):
    """An expected business outcome the agent must handle (e.g. price needs confirmation)."""
    code = "business_rule"
    http_status = HTTPStatus.UNPROCESSABLE_ENTITY


# ---------------------------------------------------------------- 5xx: our side / dependencies
class DependencyUnavailable(DaleelError):
    code = "dependency_unavailable"
    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    default_message_ar = "في ضغط على السيستم دلوقتي، جرب تاني كمان دقيقة."


class ConfigurationError(DaleelError):
    code = "configuration_error"
