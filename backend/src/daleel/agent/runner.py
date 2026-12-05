"""One customer message → one reply. Everything around the graph that must hold for EVERY turn.

    validate → own the conversation + sign the turn token → lock the conversation → run the graph (time-boxed)
    → save the transcript to MySQL → drop finished checkpoint writes → unlock → compact in the background

`handle` returns the reply; `stream` yields the status lines of the real steps first ("بدوّرلك…") and the reply
last — the chat API sends them as server-sent events. A customer who closes the page doesn't stop the turn: it
finishes and is saved, and the reply is in their history when they come back.

Failure never leaves a broken conversation: a timed-out or crashed turn gets a safe reply with no facts in it,
the half-done steps are removed from the memory, and the incident is written to the message trace.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, ConfigDict
from redis.asyncio import Redis
from sqlalchemy import select, update

from daleel.agent.checkpoint import ConversationMemory
from daleel.agent.conversations import ConversationService
from daleel.agent.graph import recursion_limit
from daleel.agent.mcp_tools import McpToolkit, ToolCallRecord
from daleel.agent.memory import Compactor
from daleel.agent.state import ProjectInfo, TourSpot, TurnContext
from daleel.agent.status import STARTED, Status, StatusFeed
from daleel.agent.window import turn_starts
from daleel.core.clock import Clock
from daleel.core.config import AgentSettings
from daleel.core.errors import Conflict, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import Building, Conversation, Message, Phase, Project, ToolCall, Unit
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import Market, MessageRole
from daleel.domain.places import GOVERNORATE_AR

log = get_logger(__name__)

FALLBACK_REPLY_AR = ("معلش، مش قادر أكمل الرد ده دلوقتي بشكل مضمون. ممكن تبعت سؤالك تاني بعد شوية، "
                     "ولو تحب أوصلك بحد من فريق المبيعات قولّي.")
BUSY_AR = "لسه بردّ على رسالتك اللي فاتت، ثانية واحدة وابعت تاني."
PROJECTS_TTL_S = 300


class TurnResult(BaseModel):
    """What the API returns for one message."""
    model_config = ConfigDict(frozen=True)

    conversation_id: uuid.UUID
    reply: str
    unit_codes: list[str]                       # cards: the API hydrates photo, price and link from the DB
    awaiting_confirmation: bool                 # the reply asks "أأكد؟" for a proposed action (UI: confirm buttons)
    suggestions: list[str]                      # 0-3 quick replies the customer can tap (passed the guard)
    message_id: int                             # the assistant message in MySQL (the history uses it)
    is_new_conversation: bool
    latency_ms: int


class ConversationLock:
    """One turn (or compaction) per conversation at a time — two messages at once can't fork the memory."""
    _RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"

    def __init__(self, redis: Redis, *, ttl_s: int, wait_s: float) -> None:
        self._redis = redis
        self._ttl_s = ttl_s
        self._wait_s = wait_s

    @asynccontextmanager
    async def hold(self, conversation_id: uuid.UUID) -> AsyncIterator[None]:
        key, token = f"lock:conversation:{conversation_id}", uuid.uuid4().hex
        deadline = time.monotonic() + self._wait_s
        while not await self._redis.set(key, token, nx=True, ex=self._ttl_s):
            if time.monotonic() >= deadline:
                raise Conflict(BUSY_AR, conversation_id=str(conversation_id))
            await asyncio.sleep(0.2)
        try:
            yield
        finally:
            await self._redis.eval(self._RELEASE, 1, key, token)            # only OUR lock, never a newer one


class TurnRunner:
    def __init__(self, *, conversations: ConversationService, toolkit: McpToolkit,
                 graph: CompiledStateGraph[Any, Any, Any, Any], memory: ConversationMemory, compactor: Compactor,
                 db: Database, clock: Clock, settings: AgentSettings) -> None:
        self._conversations = conversations
        self._toolkit = toolkit
        self._graph = graph
        self._memory = memory
        self._compactor = compactor
        self._db = db
        self._clock = clock
        self._settings = settings
        self._lock = ConversationLock(memory.redis, ttl_s=settings.lock_ttl_s, wait_s=settings.lock_wait_s)
        self._projects: tuple[ProjectInfo, ...] = ()
        self._projects_at = 0.0
        self._background: set[asyncio.Task[Any]] = set()   # compactions and turns whose listener left

    async def handle(self, customer_id: uuid.UUID, conversation_id: uuid.UUID | None, text: str, *,
                     on_status: Callable[[Status], None] | None = None, spot: TourSpot | None = None) -> TurnResult:
        """`customer_id` comes from the verified login (API layer), never from the message. `on_status` hears the
        status line of each real step (the chat stream); without it nothing is sent anywhere. `spot`: where the
        customer is in a unit's 3D tour while writing (batch T1b)."""
        message = self._validated(text)
        started = time.perf_counter()
        feed = StatusFeed(on_status)
        turn = await self._conversations.start_turn(customer_id, conversation_id)       # NotFound if not theirs
        session = turn.session
        async with self._lock.hold(session.conversation_id):                         # Conflict if still busy
            feed(STARTED)               # the first event = the turn really started (every refusal comes before it)
            ctx = TurnContext(session=session, tools=await self._toolkit.for_turn(turn.token),
                              now=self._clock.now_local(), projects=await self._load_projects(), status=feed,
                              spot=spot)
            config: RunnableConfig = {"configurable": {"thread_id": session.thread_id},
                                      "recursion_limit": recursion_limit(self._settings)}
            reply = await self._run(message, config, ctx)
            latency_ms = round((time.perf_counter() - started) * 1000)
            message_id = await self._save(session.conversation_id, message, reply, ctx, latency_ms)
            await self._memory.drop_finished_writes(session.thread_id)
        self._compact_later(session.conversation_id, session.thread_id)
        return TurnResult(conversation_id=session.conversation_id, reply=reply, unit_codes=ctx.cards,
                          awaiting_confirmation=ctx.awaiting_confirmation, suggestions=ctx.suggestions,
                          message_id=message_id, is_new_conversation=session.is_new, latency_ms=latency_ms)

    async def stream(self, customer_id: uuid.UUID, conversation_id: uuid.UUID | None,
                     text: str) -> AsyncGenerator[Status | TurnResult, None]:
        """The same turn, as it happens: Status lines, then the TurnResult last. Errors (busy, not theirs, empty
        message) are raised from the iterator. If the caller stops listening (the customer closed the page), the turn
        keeps running in the background until it is saved — cancelling it halfway would leave half a turn in memory."""
        events: asyncio.Queue[Status | None] = asyncio.Queue()
        task = asyncio.create_task(self.handle(customer_id, conversation_id, text, on_status=events.put_nowait))
        task.add_done_callback(lambda _: events.put_nowait(None))        # wakes the loop below when it ends
        try:
            while (event := await events.get()) is not None:
                yield event
            yield task.result()                                         # raises the turn's error, if any
        finally:
            if not task.done():                                         # the listener left early: let it finish
                self._background.add(task)
                task.add_done_callback(self._background.discard)
                task.add_done_callback(_log_orphan_failure)

    async def forget(self, thread_ids: tuple[str, ...]) -> None:
        """Delete these conversations' memory (the customer's data was erased; MySQL already dropped them)."""
        for thread_id in thread_ids:
            try:
                await self._memory.forget(thread_id)
            except Exception as exc:                  # the TTL removes it anyway; MySQL no longer leads to it
                log.warning("memory_not_forgotten", error=type(exc).__name__)

    async def drain(self, timeout_s: float | None = None, *, cancel: bool = False) -> bool:
        """Wait for background compactions (tests, evaluation, graceful shutdown). With `timeout_s`, never longer:
        a compaction stuck on Redis or the summary model must not freeze the caller. True when all finished;
        `cancel` stops the late ones (their lock expires or is released, the next turn compacts again)."""
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        while self._background:
            left = None if deadline is None else deadline - time.monotonic()
            if left is not None and left <= 0:
                break
            await asyncio.wait(list(self._background), timeout=left)
        if not self._background:
            return True
        log.warning("drain_timeout", pending=len(self._background), cancelled=cancel)
        if cancel:
            for task in list(self._background):
                task.cancel()
            await asyncio.gather(*list(self._background), return_exceptions=True)
        return False

    # ------------------------------------------------------------------ the turn
    def _validated(self, text: str) -> str:
        message = text.strip()
        if not message:
            raise ValidationFailed("الرسالة فاضية.")
        if len(message) > self._settings.max_message_chars:
            raise ValidationFailed(f"الرسالة طويلة أوي، ممكن تختصرها في أقل من {self._settings.max_message_chars} "
                                   "حرف؟", length=len(message))
        return message

    async def _run(self, message: str, config: RunnableConfig, ctx: TurnContext) -> str:
        try:
            async with asyncio.timeout(self._settings.turn_timeout_s):
                out = await self._graph.ainvoke({"messages": [HumanMessage(content=message)]}, config, context=ctx)
            last = out["messages"][-1]
            return last.text if isinstance(last, AIMessage) else FALLBACK_REPLY_AR
        except Exception as exc:                  # timeout, a dependency down, a bug: the customer gets a safe reply
            ctx.notes.append(f"turn_failed:{type(exc).__name__}")
            ctx.cards, ctx.awaiting_confirmation, ctx.suggestions = [], False, []
            log.exception("turn_failed", conversation_id=str(ctx.session.conversation_id))
            await self._repair(config)
            return FALLBACK_REPLY_AR

    async def _repair(self, config: RunnableConfig) -> None:
        """Remove the half-done steps of the failed turn (keep the customer's message) and add the safe reply."""
        try:
            snapshot = await self._graph.aget_state(config)
            messages = (snapshot.values or {}).get("messages", [])
            starts = turn_starts(messages)
            leftovers = messages[starts[-1] + 1:] if starts else []
            await self._graph.aupdate_state(
                config, {"messages": [*(RemoveMessage(id=m.id) for m in leftovers if m.id),
                                      AIMessage(content=FALLBACK_REPLY_AR)]}, as_node="finalize")
        except Exception:                          # the memory itself is down: nothing more to repair
            log.exception("turn_repair_failed")

    # ------------------------------------------------------------------ around the turn
    async def _load_projects(self) -> tuple[ProjectInfo, ...]:
        """The projects Daleel sells (from the DB, cached a few minutes): every project with a unit on the site — to
        buy, to rent or land (the agent phase) — with its market and governorate."""
        if not self._projects or time.monotonic() - self._projects_at > PROJECTS_TTL_S:
            async with self._db.session() as s:
                listed = (select(Phase.project_id).join(Building, Building.phase_id == Phase.id)
                          .join(Unit, Unit.building_id == Building.id).where(Unit.listed_at.is_not(None)))
                rows = list((await s.execute(select(Project.code, Project.name_ar, Project.district_ar, Project.city_ar,
                                               Project.market, Project.governorate)
                                        .where(Project.id.in_(listed))
                                        .order_by(Project.code))).all())
            rows.sort(key=lambda r: list(Market).index(r.market))         # to buy, to rent, land
            self._projects = tuple(ProjectInfo(code=r.code, name_ar=r.name_ar,
                                               location_ar=f"{r.district_ar}، {r.city_ar}", market=r.market.value,
                                               governorate=r.governorate.value,
                                               governorate_ar=GOVERNORATE_AR[r.governorate]) for r in rows)
            self._projects_at = time.monotonic()
        return self._projects

    async def _save(self, conversation_id: uuid.UUID, message: str, reply: str, ctx: TurnContext,
                    latency_ms: int) -> int:
        """The transcript and every tool call — the evidence behind each reply, kept in MySQL."""
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            s.add(Message(conversation_id=conversation_id, role=MessageRole.CUSTOMER, content=message, created_at=now))
            answer = Message(conversation_id=conversation_id, role=MessageRole.ASSISTANT, content=reply,
                             created_at=now, latency_ms=latency_ms,
                             trace={"steps": ctx.steps, "tool_calls": ctx.tool_calls, "requested": ctx.requested,
                                    "cards": ctx.cards, "awaiting_confirmation": ctx.awaiting_confirmation,
                                    "suggestions": ctx.suggestions, "status": ctx.status.sent, "notes": ctx.notes})
            s.add(answer)
            await s.flush()
            s.add_all(_tool_rows(answer.id, ctx.tools.calls))
            await s.execute(update(Conversation).where(Conversation.id == conversation_id)
                            .values(last_message_at=now))
            await uow.commit()
            return answer.id

    def _compact_later(self, conversation_id: uuid.UUID, thread_id: str) -> None:
        async def run() -> None:
            try:
                async with self._lock.hold(conversation_id):
                    if await self._compactor.compact(conversation_id, thread_id):
                        await self._memory.drop_finished_writes(thread_id)
            except Exception:                      # next turn tries again; the reply already went out
                log.exception("compaction_failed", conversation_id=str(conversation_id))

        task = asyncio.create_task(run())
        self._background.add(task)
        task.add_done_callback(self._background.discard)


def _log_orphan_failure(task: asyncio.Task[TurnResult]) -> None:
    """A turn nobody was listening to any more: its failure still reaches the log (handle already saved a fallback
    reply for crashes inside the graph; this catches the rest, e.g. the lock was busy)."""
    if not task.cancelled() and (exc := task.exception()) is not None:
        log.warning("orphan_turn_failed", error=type(exc).__name__)


def _tool_rows(message_id: int, calls: Sequence[ToolCallRecord]) -> list[ToolCall]:
    return [ToolCall(message_id=message_id, server=c.server.value, tool=c.tool, arguments=c.arguments,
                     result=c.result, ok=c.ok, duration_ms=c.duration_ms) for c in calls]
