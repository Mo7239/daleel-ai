"""Which conversation a turn runs in, and proof that it belongs to the customer who sent the message.

The LangGraph checkpoint key (thread_id) is the conversation id. A customer can only open their OWN conversations;
somebody else's, a made-up id, or a deleted account all get the same NotFound, so ids can't be probed.
Each turn then gets its own short-lived token naming exactly this customer + conversation: the only identity the
MCP tools will ever see (it also says whether the customer is a guest who hasn't signed up yet). A customer who
logs out and back in with another account gets a token for that account, which cannot open the first account's
conversations.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select

from daleel.core.errors import NotFound
from daleel.core.ids import new_id
from daleel.core.logging import get_logger
from daleel.db.models import Conversation, Customer, Lead
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.mcp_servers.auth import AgentTokenIssuer, Caller
from daleel.services.leads import ProjectDirectory, ensure_lead

log = get_logger(__name__)

_NOT_FOUND_AR = "المحادثة دي مش موجودة."


@dataclass(frozen=True, slots=True)
class ChatSession:
    """The conversation a turn runs in (input to the agent graph)."""
    conversation_id: uuid.UUID
    thread_id: str                              # LangGraph checkpoint key (= str(conversation_id))
    customer_id: uuid.UUID                      # from the customer's login, never from the model
    lead_id: uuid.UUID                          # the customer's lead in the project this deployment sells
    is_new: bool                                # True = created by this turn (first message)


@dataclass(frozen=True, slots=True)
class Turn:
    """Everything a turn needs to start: where it runs, and the token its tool calls must carry."""
    session: ChatSession
    token: str = field(repr=False)              # signed MCP token for THIS turn only; never logged or shown


class ConversationService:
    def __init__(self, db: Database, projects: ProjectDirectory, issuer: AgentTokenIssuer) -> None:
        self._db = db
        self._projects = projects
        self._issuer = issuer

    async def start_turn(self, customer_id: uuid.UUID, conversation_id: uuid.UUID | None) -> Turn:
        """Open the customer's conversation (or a new one when `conversation_id` is None) and sign the turn token.

        `customer_id` must come from the verified login (API layer). Raises NotFound for anybody else's id."""
        session = (await self._open(customer_id, conversation_id) if conversation_id is not None
                   else await self._create(customer_id))
        async with self._db.session() as s:
            guest = bool(await s.scalar(select(Customer.is_guest).where(Customer.id == customer_id)))
        token = self._issuer.issue(Caller(customer_id=customer_id, conversation_id=session.conversation_id,
                                          is_guest=guest))
        return Turn(session=session, token=token)

    async def _create(self, customer_id: uuid.UUID) -> ChatSession:
        lead_id = await ensure_lead(self._db, customer_id, await self._projects.project_id())   # NotFound if deleted
        conversation_id = new_id()
        async with UnitOfWork(self._db) as uow:
            uow.session.add(Conversation(id=conversation_id, lead_id=lead_id, thread_id=str(conversation_id)))
            await uow.commit()
        log.info("conversation_created", conversation_id=str(conversation_id), lead_id=str(lead_id))
        return ChatSession(conversation_id=conversation_id, thread_id=str(conversation_id), customer_id=customer_id,
                           lead_id=lead_id, is_new=True)

    async def _open(self, customer_id: uuid.UUID, conversation_id: uuid.UUID) -> ChatSession:
        stmt = (select(Conversation.thread_id, Lead.id.label("lead_id"), Lead.customer_id, Customer.deleted_at)
                .join(Lead, Conversation.lead_id == Lead.id)
                .join(Customer, Lead.customer_id == Customer.id)
                .where(Conversation.id == conversation_id))
        async with self._db.session() as s:
            row = (await s.execute(stmt)).one_or_none()
        if row is None or row.customer_id != customer_id or row.deleted_at is not None:
            reason = ("missing" if row is None else "deleted_customer" if row.deleted_at is not None
                      else "other_customer")
            log.warning("conversation_refused", conversation_id=str(conversation_id), reason=reason)
            raise NotFound(_NOT_FOUND_AR, reason=reason, conversation_id=str(conversation_id))
        return ChatSession(conversation_id=conversation_id, thread_id=row.thread_id, customer_id=customer_id,
                           lead_id=row.lead_id, is_new=False)
