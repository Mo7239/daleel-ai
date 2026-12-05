"""The customer chat: /chat/* (a signed-in customer; the customer id comes from the token, never the body).

POST /chat/messages answers with server-sent events (text/event-stream), one per step of the turn:

    event: status   data: {"key": "search_units", "text": "بدوّرلك على وحدات تناسبك…"}     (0..n, the first is "started")
    event: reply    data: {"conversation_id", "message_id", "text", "cards", "suggestions",
                           "awaiting_confirmation", "is_new_conversation"}                    (the last event)
    event: error    data: {"code", "message_ar"}                     (instead of reply, if the turn broke midway)
    : ping                                                           (every 15 s of silence: keeps proxies open)

Refusals come BEFORE the stream, as normal JSON errors: 422 empty/long text, 404 not their conversation,
409 the last message is still being answered, 429 too many messages, 503 chat not running.
The browser reads it with fetch() (EventSource can't send the Authorization header).

A visitor (not signed in) gets ONE message (services/guests.py):
    POST /chat/guest/messages   the same stream, for a guest named by the `daleel_guest` cookie (set on the first
                                message, after the captcha). A second message → 403 sign_up_required.
    GET  /chat/guest            the guest's conversation (to show it again after a reload). 404 = none.
    POST /chat/claim            signed in: the guest's conversation moves to this account → its id (or null).

Talking to Daleel (batch V1, services/voice.py; signed-in customers only):
    GET  /chat/voice                              what the voice screen may offer now: {listen, speak, max_seconds}
    POST /chat/voice/transcribe                   the body is the recording (a WAV) → {text, seconds}; the text is
                                                  then sent with POST /chat/messages and "voice": true
    POST /chat/messages/{id}/speech               make that reply's voice → {state}: waiting · working · ready · failed
    GET  /chat/messages/{id}/speech               the job's state now (polled)
    GET  /chat/messages/{id}/speech/audio         the WAV
Refusals: 422 not a WAV / too long / no_speech, 429 their 15 an hour, 503 voice_busy (the site's limit, or too many
waiting) or voice_unavailable (no Cohere key, Cohere or the voice service down).
"""
from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from daleel.agent.chat import (
    ChatEvent,
    ChatService,
    ChatStream,
    ConversationOut,
    ErrorEvent,
    HistoryOut,
    ReplyEvent,
    StatusEvent,
)
from daleel.agent.state import TourSpot
from daleel.api.cookies import GUEST_COOKIE, require_our_origin
from daleel.api.deps import CAPTCHA_HEADER, CallerDep, ContainerDep, CustomerDep
from daleel.core.errors import DaleelError, DependencyUnavailable, NotFound, ValidationFailed
from daleel.services.guests import GUEST_DAYS
from daleel.services.voice import SpeechOut, TranscriptOut, VoiceStatusOut

router = APIRouter(prefix="/chat", tags=["chat"])

HEARTBEAT_S = 15.0
MAX_TEXT = 4000                 # the request's hard cap; the agent's own (shorter) limit answers with a clear message
GUEST_MAX_TEXT = 2000           # a guest's message is checked BEFORE their one turn is spent (= the agent's limit)
AUDIO_BYTES_PER_S = 96_000      # the upload cap: a second of 48 kHz 16-bit mono (the browser sends 16 kHz: 32 KB/s)
_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}      # no caching, no proxy buffering


class ChatUnavailable(DependencyUnavailable):
    code = "chat_unavailable"
    default_message_ar = "الشات مش متاح دلوقتي، جرّب تاني كمان شوية."


def get_chat(request: Request) -> ChatService:
    """The chat service built at startup (None when the agent couldn't start: Redis without its modules ...)."""
    chat: ChatService | None = getattr(request.app.state, "chat", None)
    if chat is None:
        raise ChatUnavailable()
    return chat


ChatDep = Annotated[ChatService, Depends(get_chat)]


class TourSpotIn(BaseModel):
    """Where the customer is in a unit's 3D tour while writing (batch T1b). Shapes only: the tools check the unit
    and the room against the real plan."""
    unit_code: str = Field(pattern=r"^[A-Za-z]{1,3}-\d{3}$")
    room: str = Field(pattern=r"^[a-z][a-z0-9_]{0,29}$")
    facing: float = Field(ge=0, le=1)                  # the 360° u they look at


class ChatIn(BaseModel):
    """Input: one customer message. No conversation_id = start a new conversation. voice: said in the voice screen
    (the text came from POST /chat/voice/transcribe) — only a label ("صوت"), it changes nothing in the turn.
    tour: sent from a unit's 3D tour page — the room they stand in and where they look (batch T1b)."""
    conversation_id: uuid.UUID | None = None
    text: str = Field(max_length=MAX_TEXT)
    voice: bool = False
    tour: TourSpotIn | None = None


class ConversationsOut(BaseModel):
    """Output: the customer's conversations, the most recent first."""
    conversations: list[ConversationOut]


@router.post("/messages")
async def send_message(body: ChatIn, who: CustomerDep, caller: CallerDep, chat: ChatDep) -> StreamingResponse:
    spot = TourSpot(body.tour.unit_code.upper(), body.tour.room, body.tour.facing) if body.tour else None
    stream = await chat.send(who.subject_id, body.conversation_id, body.text, caller.ip,   # refusals raise here
                             voice=body.voice, spot=spot)
    return StreamingResponse(_sse(stream), media_type="text/event-stream", headers=_SSE_HEADERS)


@router.get("/conversations")
async def conversations(who: CustomerDep, chat: ChatDep) -> ConversationsOut:
    return ConversationsOut(conversations=await chat.conversations(who.subject_id))


@router.get("/conversations/{conversation_id}/messages")
async def history(conversation_id: uuid.UUID, who: CustomerDep, chat: ChatDep,
                  before: Annotated[int | None, Query(ge=1)] = None,
                  limit: Annotated[int, Query(ge=1, le=50)] = 30) -> HistoryOut:
    return await chat.history(who.subject_id, conversation_id, before=before, limit=limit)


class GuestIn(BaseModel):
    """Input: a visitor's one message (no conversation: it always starts one)."""
    text: str = Field(max_length=MAX_TEXT)

    @field_validator("text")
    @classmethod
    def _sendable(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("الرسالة فاضية.")
        if len(v.strip()) > GUEST_MAX_TEXT:
            raise ValueError(f"الرسالة طويلة أوي، ممكن تختصرها في أقل من {GUEST_MAX_TEXT} حرف؟")
        return v


class ClaimOut(BaseModel):
    """Output: the conversation that moved to the account (null = there was no guest conversation)."""
    conversation_id: uuid.UUID | None


@router.post("/guest/messages")
async def guest_message(body: GuestIn, request: Request, c: ContainerDep, caller: CallerDep,
                        chat: ChatDep) -> StreamingResponse:
    require_our_origin(request, c.settings.api.allowed_origins)          # the cookie is sent automatically
    guest = await c.guests.admit(request.cookies.get(GUEST_COOKIE.name), caller.ip,
                                 request.headers.get(CAPTCHA_HEADER))
    await c.guests.take_turn(guest.customer_id)
    try:
        stream = await chat.send(guest.customer_id, None, body.text, caller.ip)
    except DaleelError:
        await c.guests.give_back(guest.customer_id)                     # refused before the agent ran
        raise
    response = StreamingResponse(_sse(stream), media_type="text/event-stream", headers=_SSE_HEADERS)
    if guest.new_key is not None:
        response.set_cookie(GUEST_COOKIE.name, guest.new_key, max_age=GUEST_DAYS * 86_400, path=GUEST_COOKIE.path,
                            secure=c.settings.api.cookie_secure, httponly=True, samesite="lax")
    return response


@router.get("/guest")
async def guest_conversation(request: Request, c: ContainerDep, chat: ChatDep) -> HistoryOut:
    guest_id = await c.guests.find(request.cookies.get(GUEST_COOKIE.name))
    conversation_id = await c.guests.conversation(guest_id) if guest_id is not None else None
    if guest_id is None or conversation_id is None:
        raise NotFound("مفيش محادثة لسه.", reason="no guest conversation")
    return await chat.history(guest_id, conversation_id)


@router.post("/claim")
async def claim(request: Request, who: CustomerDep, c: ContainerDep) -> JSONResponse:
    require_our_origin(request, c.settings.api.allowed_origins)
    moved = await c.guests.claim(request.cookies.get(GUEST_COOKIE.name), who.subject_id)
    response = JSONResponse(ClaimOut(conversation_id=moved).model_dump(mode="json"))
    response.delete_cookie(GUEST_COOKIE.name, path=GUEST_COOKIE.path, secure=c.settings.api.cookie_secure,
                           httponly=True, samesite="lax")
    return response


# ------------------------------------------------------------------------------------------------ voice
@router.get("/voice")
async def voice_status(who: CustomerDep, c: ContainerDep) -> VoiceStatusOut:
    return await c.voice.status()


@router.post("/voice/transcribe")
async def transcribe(request: Request, who: CustomerDep, c: ContainerDep) -> TranscriptOut:
    wav = await _read_capped(request, (c.settings.voice.max_seconds + 2) * AUDIO_BYTES_PER_S)
    return await c.voice.transcribe(who.subject_id, wav)


@router.post("/messages/{message_id}/speech")
async def request_speech(message_id: Annotated[int, Path(ge=1)], who: CustomerDep, c: ContainerDep) -> SpeechOut:
    return await c.voice.request_speech(who.subject_id, message_id)


@router.get("/messages/{message_id}/speech")
async def speech(message_id: Annotated[int, Path(ge=1)], who: CustomerDep, c: ContainerDep) -> SpeechOut:
    return await c.voice.speech(who.subject_id, message_id)


@router.get("/messages/{message_id}/speech/audio")
async def speech_audio(message_id: Annotated[int, Path(ge=1)], who: CustomerDep, c: ContainerDep) -> FileResponse:
    path = await c.voice.audio(who.subject_id, message_id)
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=3600"})


async def _read_capped(request: Request, limit: int) -> bytes:
    """The request body, refused as soon as it passes `limit` bytes (never read whole into memory first)."""
    too_long = ValidationFailed("الرسالة الصوتية طويلة أوي.")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise too_long
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise too_long
    if not body:
        raise ValidationFailed("مفيش تسجيل.")
    return bytes(body)


async def _sse(stream: ChatStream) -> AsyncIterator[str]:
    yield sse_event(stream.first)
    while True:
        try:
            event = await asyncio.wait_for(stream.next(), HEARTBEAT_S)
        except TimeoutError:
            yield ": ping\n\n"
            continue
        if event is None:
            return
        yield sse_event(event)


def sse_event(event: ChatEvent) -> str:
    """Input: one chat event. Output: its text on the wire ("event: …\\ndata: {json}\\n\\n", one line of JSON)."""
    name: str
    data: dict[str, Any]
    match event:
        case StatusEvent(status=s):
            name, data = "status", {"key": s.key, "text": s.text}
        case ReplyEvent(reply=r):
            name, data = "reply", r.model_dump(mode="json")
        case ErrorEvent(error=e):
            name, data = "error", {"code": e.code, "message_ar": e.message_ar}
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
