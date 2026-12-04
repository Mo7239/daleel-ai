"""Talk to the agent in the terminal — the real model, the real MCP servers, MySQL and Redis 8.

    python -m scripts.chat                      # a fresh demo customer, a new conversation
    python -m scripts.chat --email you@x.com    # continue as an existing customer (latest conversation)
    python -m scripts.chat --new                # same customer, but start a new conversation

Start the 5 MCP servers first (python -m scripts.run_mcp <server>). Type /trace to see the last turn's tool calls,
/quit to leave. Viewing slots for the coming days are generated on start.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import uuid

from sqlalchemy import desc, select

from daleel.agent.wiring import open_agent
from daleel.core.clock import SystemClock
from daleel.core.config import get_settings
from daleel.core.logging import configure_logging
from daleel.db.models import Conversation, Customer, Lead, Message, ToolCall
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.services.leads import ProjectDirectory
from daleel.services.slots import SlotPlanner


async def _customer(db: Database, email: str | None) -> uuid.UUID:
    async with db.session() as s:
        if email:
            found = await s.scalar(select(Customer.id).where(Customer.email == email))
            if found is None:
                raise SystemExit(f"no customer with email {email}")
            return found
    tag = uuid.uuid4().hex[:6]
    async with UnitOfWork(db) as uow:
        c = Customer(full_name="عميل تجربة", first_name="كريم", phone_e164=f"+2011{int(tag, 16) % 10**8:08d}",
                     email=f"demo.{tag}@example.com", password_hash="x")
        uow.session.add(c)
        await uow.commit()
        print(f"(demo customer: {c.email})")
        return c.id


async def _latest_conversation(db: Database, customer_id: uuid.UUID) -> uuid.UUID | None:
    async with db.session() as s:
        return await s.scalar(select(Conversation.id).join(Lead).where(Lead.customer_id == customer_id)
                              .order_by(desc(Conversation.last_message_at)).limit(1))


async def _print_trace(db: Database, conversation_id: uuid.UUID) -> None:
    async with db.session() as s:
        message = await s.scalar(select(Message).where(Message.conversation_id == conversation_id)
                                 .order_by(desc(Message.id)).limit(1))
        if message is None:
            return
        calls = (await s.scalars(select(ToolCall).where(ToolCall.message_id == message.id))).all()
    print(f"  trace: {json.dumps(message.trace, ensure_ascii=False)} · {message.latency_ms} ms")
    for c in calls:
        print(f"  {'✓' if c.ok else '✗'} {c.tool}({json.dumps(c.arguments, ensure_ascii=False)}) "
              f"{c.duration_ms} ms → {json.dumps(c.result, ensure_ascii=False)[:300]}")


async def main(email: str | None, new: bool) -> None:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    projects = ProjectDirectory(db, settings.app.project_code)
    await SlotPlanner(db, SystemClock(settings.app.tz), settings.booking).ensure(await projects.project_id())
    customer = await _customer(db, email)
    conversation = None if new or not email else await _latest_conversation(db, customer)
    print(f"model: {settings.llm.agent_model} · /trace · /quit\n")
    try:
        async with open_agent(settings, db) as runner:
            while True:
                text = await asyncio.to_thread(input, "أنت: ")
                if text.strip() == "/quit":
                    break
                if text.strip() == "/trace":
                    if conversation:
                        await _print_trace(db, conversation)
                    continue
                try:
                    result = await runner.handle(customer, conversation, text)
                except Exception as exc:                          # show domain errors (too long, busy...) and go on
                    details = getattr(exc, "context", None)           # e.g. which tools a server is missing
                    print(f"  ({type(exc).__name__}: {getattr(exc, 'message_ar', exc)})"
                          + (f"\n  {json.dumps(details, ensure_ascii=False, default=str)}" if details else ""))
                    continue
                conversation = result.conversation_id
                cards = f"   [كروت: {', '.join(result.unit_codes)}]" if result.unit_codes else ""
                confirm = "   [أزرار: أكّد / لأ]" if result.awaiting_confirmation else ""
                print(f"دليل: {result.reply}{cards}{confirm}   ({result.latency_ms} ms)\n")
    finally:
        await db.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email", help="continue as this existing customer")
    parser.add_argument("--new", action="store_true", help="start a new conversation")
    args = parser.parse_args()
    asyncio.run(main(args.email, args.new))
