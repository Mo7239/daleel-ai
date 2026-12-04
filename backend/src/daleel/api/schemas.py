"""Request and response bodies of the auth endpoints. Inputs are size-capped here; the services do the real rules."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from daleel.auth.codes import CodeSent
from daleel.auth.customers import CustomerView
from daleel.auth.sessions import IssuedSession, SessionView
from daleel.domain.enums import ContactKind, NotifyChannel, StaffRole


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------- inputs
class RegisterIn(In):
    """Signup form. The phone is required (the sales team calls it; not verified until SMS is live); the email gets
    the code. The service checks both."""
    full_name: str = Field(max_length=80)
    email: str | None = Field(None, max_length=254)
    phone: str | None = Field(None, max_length=32)
    password: str = Field(max_length=128)
    marketing_opt_in: bool = False


class ContactIn(In):
    """A contact the code was sent to (which kind, and the value as typed)."""
    kind: ContactKind = ContactKind.EMAIL
    contact: str = Field(max_length=254)


class CodeIn(ContactIn):
    code: str = Field(max_length=12)


class LoginIn(In):
    """Email or (verified) phone in one box."""
    identifier: str = Field(max_length=254)
    password: str = Field(max_length=128)


class ForgotIn(In):
    identifier: str = Field(max_length=254)


class ResetIn(In):
    identifier: str = Field(max_length=254)
    code: str = Field(max_length=12)
    new_password: str = Field(max_length=128)


class StaffLoginIn(In):
    phone: str = Field(max_length=20)                # the mobile number the admin registered
    password: str = Field(max_length=128)


class PasswordChangeIn(In):
    current_password: str = Field(max_length=128)
    new_password: str = Field(max_length=128)


# ---------------------------------------------------------------- outputs
class CodeSentOut(BaseModel):
    """After any "send me a code" — the same shape whether or not anything was sent (see auth/customers.py)."""
    to: str                       # masked: "s***@gmail.com"
    expires_in_s: int
    resend_after_s: int

    @classmethod
    def of(cls, sent: CodeSent) -> CodeSentOut:
        return cls(to=sent.to, expires_in_s=sent.expires_in_s, resend_after_s=sent.resend_after_s)


class AccessOut(BaseModel):
    """The access token for the page's memory (never localStorage). The refresh token is in the cookie."""
    access_token: str
    access_expires_at: datetime
    token_type: str = "Bearer"

    @classmethod
    def of(cls, session: IssuedSession) -> AccessOut:
        return cls(access_token=session.access.token, access_expires_at=session.access.expires_at)


class CustomerOut(BaseModel):
    """The customer's own account."""
    id: uuid.UUID
    full_name: str
    first_name: str
    email: str | None
    email_verified: bool
    phone: str | None
    phone_verified: bool
    notify_channel: NotifyChannel
    marketing_email: bool
    marketing_whatsapp: bool

    @classmethod
    def of(cls, v: CustomerView) -> CustomerOut:
        return cls(id=v.id, full_name=v.full_name, first_name=v.first_name, email=v.email,
                   email_verified=v.email_verified, phone=v.phone, phone_verified=v.phone_verified,
                   notify_channel=v.notify_channel, marketing_email=v.marketing_email,
                   marketing_whatsapp=v.marketing_whatsapp)


class SignedInOut(AccessOut):
    customer: CustomerOut


class StaffSignedInOut(AccessOut):
    role: StaffRole
    first_name: str
    must_change_password: bool    # true → the dashboard opens "choose your password" before anything else


class StaffMeOut(BaseModel):
    id: uuid.UUID
    full_name: str
    phone: str | None             # "01012345678"
    role: StaffRole
    must_change_password: bool


class DeviceOut(BaseModel):
    """One signed-in device on the "devices" page."""
    id: uuid.UUID
    created_at: datetime
    last_used_at: datetime
    user_agent: str | None
    ip: str | None
    current: bool

    @classmethod
    def of(cls, v: SessionView) -> DeviceOut:
        return cls(id=v.id, created_at=v.created_at, last_used_at=v.last_used_at, user_agent=v.user_agent, ip=v.ip,
                   current=v.current)


class EndedOut(BaseModel):
    ended: int
