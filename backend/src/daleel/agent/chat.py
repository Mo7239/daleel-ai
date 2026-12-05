"""The customer chat: send a message and watch the turn happen, list past conversations, read one back.

    send ─ limits ─ start the turn in a task ─ wait for its FIRST event ─┬─ an error → raised (plain HTTP 4xx)
                                                                       └─ "started" → ChatStream (the SSE body)
    the task: status lines … → cards from the DB → save them with the reply → the reply event → end

Every refusal (too many messages, empty or long text, not their conversation, the last message still being
answered) happens BEFORE the turn's first status line, so the API answers it with a normal status code. After that,
a failure arrives as an `error` event inside the stream.

A message spoken in the voice screen (voice=true) is the same turn; its customer message is marked "voice" in
message.display, so the chat and the team see "صوت" on it.

The task is independent of the browser: a customer who closes the page mid-turn still gets the reply and its cards
saved, and sees them in the history next time.
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from daleel.agent.runner import TurnRunner
from daleel.agent.state import TourSpot
from daleel.agent.status import Status
from daleel.auth.ratelimit import FixedWindowLimiter
from daleel.core.errors import DaleelError, NotFound
from daleel.core.logging import get_logger
from daleel.db.models import Conversation, Lead, Message
from daleel.db.session import Database
from daleel.domain.enums import MessageRole
from daleel.services.cards import CardBuilder, UnitCard

log = get_logger(__name__)

PER_CUSTOMER = (10, 30)                 # at most 10 messages per 30 s per customer (a human never types faster)
PER_IP = (20, 30)                       # and 20 per 30 s per IP (an office or a family behind one router)
TITLE_CHARS = 60
HISTORY_PAGE = 30
CONVERSATIONS_PAGE = 50
NOT_FOUND_AR = "المحادثة دي مش موجودة."
_SHOWN_ROLES = (MessageRole.CUSTOMER, MessageRole.ASSISTANT, MessageRole.STAFF)


# ---------------------------------------------------------------------------------------------------------- output
class Display(BaseModel):
    """What the chat screen shows with an assistant reply. Saved in message.display (a snapshot)."""
    cards: list[UnitCard] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)       # quick replies (only under the latest reply)
    awaiting_confirmation: bool = False                        # confirm buttons (only under the latest reply)
    spoken: bool = False                                       # its voice was made once: "اسمعه تاني"


class ReplyOut(Display):
    """Output: the SSE `reply` event — the last event of a turn."""
    conversation_id: uuid.UUID
    message_id: int
    text: str
    is_new_conversation: bool


@dataclass(frozen=True, slots=True)
class StatusEvent:
    status: Status


@dataclass(frozen=True, slots=True)
class ReplyEvent:
    reply: ReplyOut


@dataclass(frozen=True, slots=True)
class ErrorEvent:
    error: DaleelError


ChatEvent = StatusEvent | ReplyEvent | ErrorEvent


class ChatStream:
    """One turn's events, in order. `first` is already known (the "started" status); `next()` gives the rest and
    None at the end."""

    def __init__(self, first: StatusEvent, queue: asyncio.Queue[ChatEvent | None]) -> None:
        self.first = first
        self._queue = queue

    async def next(self) -> ChatEvent | None:
        return await self._queue.get()


class ConversationOut(BaseModel):
    """Output: one row of the conversations list (newest first)."""
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    title: str                          # the customer's first message, cut at 60 characters
    last_message_at: datetime | None


class MessageOut(Display):
    """Output: one message of the history. Cards on every assistant message; quick replies and confirm buttons only
    on the conversation's latest message (an old question can't be confirmed any more). `voice`: a customer message
    that was spoken (the voice screen)."""
    id: int
    role: Literal["customer", "assistant", "staff"]
    text: str
    created_at: datetime
    voice: bool = False


class HistoryOut(BaseModel):
    """Output: a page of a conversation, oldest first. `has_more`: older messages exist (ask with before=<first id>)."""
    conversation_id: uuid.UUID
    messages: list[MessageOut]
    has_more: bool


# ---------------------------------------------------------------------------------------------------------- service
class ChatService:
    def __init__(self, runner: TurnRunner, cards: CardBuilder, db: Database, redis: Redis, *,
                 namespace: str = "chat") -> None:
        self._runner = runner
        self._cards = cards
        self._db = db
        self._limits = FixedWindowLimiter(redis, namespace)
        self._tasks: set[asyncio.Task[None]] = set()

    async def send(self, customer_id: uuid.UUID, conversation_id: uuid.UUID | None, text: str,
                   ip: str | None, *, voice: bool = False, spot: TourSpot | None = None) -> ChatStream:
        """Input: the customer (from the token), their conversation (None = a new one), the text, the caller's IP,
        whether it was spoken (the voice screen), where they are in a unit's 3D tour (batch T1b). Output: the turn's
        stream, already started. Raises the refusals (RateLimited, ValidationFailed, NotFound, Conflict) before
        anything is streamed."""
        await self._limits.hit(f"customer:{customer_id}", *PER_CUSTOMER)
        if ip:
            await self._limits.hit(f"ip:{ip}", *PER_IP)
        queue: asyncio.Queue[ChatEvent | None] = asyncio.Queue()
        task = asyncio.create_task(self._drive(queue, customer_id, conversation_id, text, voice, spot))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        first = await queue.get()
        if isinstance(first, ErrorEvent):
            raise first.error
        assert isinstance(first, StatusEvent), first        # the turn always says "started" before anything else
        return ChatStream(first, queue)

    async def _drive(self, queue: asyncio.Queue[ChatEvent | None], customer_id: uuid.UUID,
                     conversation_id: uuid.UUID | None, text: str, voice: bool, spot: TourSpot | None) -> None:
        try:
            result = await self._runner.handle(customer_id, conversation_id, text, spot=spot,
                                               on_status=lambda s: queue.put_nowait(StatusEvent(s)))
            if voice:
                await self.mark_voice(result.conversation_id, result.message_id)
            display = Display(cards=await self._cards.build(result.unit_codes), suggestions=result.suggestions,
                              awaiting_confirmation=result.awaiting_confirmation)
            await self._save_display(result.message_id, display)
            queue.put_nowait(ReplyEvent(ReplyOut(conversation_id=result.conversation_id,
                                                 message_id=result.message_id, text=result.reply,
                                                 is_new_conversation=result.is_new_conversation,
                                                 **display.model_dump())))
        except DaleelError as exc:
            queue.put_nowait(ErrorEvent(exc))
        except Exception:                                   # a bug: the customer gets the generic message
            log.exception("chat_turn_failed")
            queue.put_nowait(ErrorEvent(DaleelError()))
        finally:
            queue.put_nowait(None)

    async def _save_display(self, message_id: int, display: Display) -> None:
        """The reply is already saved; without this its cards are missing from the history (the live reply still
        has them). Logged, never raised: the customer is waiting for the answer."""
        try:
            async with self._db.session() as s:
                await s.execute(update(Message).where(Message.id == message_id)
                                .values(display=display.model_dump(mode="json")))
                await s.commit()
        except Exception:
            log.exception("chat_display_not_saved", message_id=message_id)

    async def mark_voice(self, conversation_id: uuid.UUID, reply_id: int) -> None:
        """The customer message this reply answers was spoken: display.voice = true (logged, never raised)."""
        try:
            async with self._db.session() as s:
                m = await s.scalar(select(Message).where(Message.conversation_id == conversation_id,
                                                         Message.role == MessageRole.CUSTOMER, Message.id < reply_id)
                                   .order_by(Message.id.desc()).limit(1))
                if m is not None:
                    m.display = {**(m.display or {}), "voice": True}
                    await s.commit()
        except Exception:
            log.exception("chat_voice_not_marked", reply_id=reply_id)

    async def forget(self, thread_ids: tuple[str, ...]) -> None:
        """The erased customer's conversations: their memory in Redis goes too."""
        await self._runner.forget(thread_ids)

    async def drain(self, timeout_s: float) -> None:
        """Let turns in flight finish (shutdown): their replies get saved instead of cut halfway."""
        if self._tasks:
            await asyncio.wait(list(self._tasks), timeout=timeout_s)

    # ------------------------------------------------------------------------------------------------ history
    async def conversations(self, customer_id: uuid.UUID, limit: int = CONVERSATIONS_PAGE) -> list[ConversationOut]:
        """The customer's conversations that have messages, the most recent first."""
        first = (select(Message.conversation_id, func.min(Message.id).label("first_id"))
                 .where(Message.role == MessageRole.CUSTOMER).group_by(Message.conversation_id).subquery())
        stmt = (select(Conversation.id, Conversation.last_message_at, Message.content)
                .join(Lead, Conversation.lead_id == Lead.id)
                .join(first, first.c.conversation_id == Conversation.id)
                .join(Message, Message.id == first.c.first_id)
                .where(Lead.customer_id == customer_id)
                .order_by(Conversation.last_message_at.desc(), Conversation.id).limit(limit))
        async with self._db.session() as s:
            rows = (await s.execute(stmt)).all()
        return [ConversationOut(id=r.id, title=title_of(r.content), last_message_at=r.last_message_at) for r in rows]

    async def history(self, customer_id: uuid.UUID, conversation_id: uuid.UUID, *, before: int | None = None,
                      limit: int = HISTORY_PAGE) -> HistoryOut:
        """A page of the conversation, oldest first; `before` = a message id to page further back.
        NotFound for anybody else's conversation (same answer as a made-up id)."""
        async with self._db.session() as s:
            owner = await s.scalar(select(Lead.customer_id).join(Conversation, Conversation.lead_id == Lead.id)
                                   .where(Conversation.id == conversation_id))
            if owner != customer_id:
                raise NotFound(NOT_FOUND_AR, conversation_id=str(conversation_id))
            stmt = (select(Message).where(Message.conversation_id == conversation_id,
                                          Message.role.in_(_SHOWN_ROLES))
                    .order_by(Message.id.desc()).limit(limit + 1))
            if before is not None:
                stmt = stmt.where(Message.id < before)
            rows = list((await s.scalars(stmt)).all())
        has_more = len(rows) > limit
        page = list(reversed(rows[:limit]))
        newest = page[-1].id if page and before is None else None
        return HistoryOut(conversation_id=conversation_id, has_more=has_more,
                          messages=[_message_out(m, latest=m.id == newest) for m in page])


def title_of(first_message: str) -> str:
    """Input: the customer's first message. Output: one line of at most 60 characters ("…" when cut)."""
    line = " ".join(first_message.split())
    return line if len(line) <= TITLE_CHARS else line[:TITLE_CHARS - 1].rstrip() + "…"


def _message_out(m: Message, *, latest: bool) -> MessageOut:
    shown: dict[str, Any] = {}
    if m.role is MessageRole.ASSISTANT and m.display:
        try:
            display = Display.model_validate(m.display)
        except ValidationError:                 # a snapshot from an older card shape: the text alone still reads
            log.warning("chat_display_unreadable", message_id=m.id)
            display = Display()
        shown = {"cards": display.cards, "spoken": display.spoken}
        if latest:
            shown |= {"suggestions": display.suggestions, "awaiting_confirmation": display.awaiting_confirmation}
    elif m.role is MessageRole.CUSTOMER and m.display:
        shown = {"voice": m.display.get("voice") is True}
    return MessageOut(id=m.id, role=m.role.value, text=m.content, created_at=m.created_at, **shown)
