"""The agent graph: one ReAct loop over the 22 MCP tools, with code around it.

    load_context (code) → agent (LLM) ⇄ tools (code: write gate + limits)
                            ↓ reply(text, awaiting_confirmation, suggestions)
                          review (code) → finalize (code: cards, SHOWN)
                            ↑ back to the agent when the reply contradicts what happened

The model decides WHAT to do; code decides what is ALLOWED: which tools exist (bound per turn to the customer's
token), how many steps and calls a turn may take, that an action needs a confirmation in a later message, and
which units become cards.

The model answers through the `reply` tool, so every answer says in a structured field whether it asks the
customer to confirm an action. That lets code check two things words alone can't show:
  * it asks "أأكد؟" but registered nothing → the customer's "أيوه" would be asked again (the double question);
  * an action came back `needs_confirmation` but the reply doesn't ask → it may claim "تم الحجز" when nothing ran.
Either way the model gets one chance to fix it. Then the reply guard (guard.py): every figure and code must come
from a tool result the model can see. A reply that still fails after the retries is never sent: the customer gets
a safe reply with no figures instead.

The profile tool is for CODE only, never offered to the model: `load_context` loads it every turn and renders it
in <customer>. Units are recorded as SHOWN by `finalize`, once per unit (the model still records liked / rejected).
A ticket for a reason that already has an open ticket is answered with that ticket — nothing new would happen, so
there is nothing for the customer to confirm.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolCall, ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel, Field

from daleel.agent.codes import codes_from_tool_contents, parse_tool_content, unit_codes_in
from daleel.agent.context import keep_seen, render_context
from daleel.agent.guard import ReplyGuard, feedback, is_evidence
from daleel.agent.prompt import model_input
from daleel.agent.state import AgentState, SeenUnit, TurnContext
from daleel.agent.status import CHECKING, WRITING
from daleel.agent.window import model_view, turn_starts
from daleel.agent.write_gate import decide, expire, needs_confirmation
from daleel.core.config import AgentSettings
from daleel.core.errors import DependencyUnavailable
from daleel.core.logging import get_logger
from daleel.domain.crm import CustomerProfile

log = get_logger(__name__)

MAX_CARDS = 9
CODE_ONLY_TOOLS = frozenset({"get_customer_profile"})       # already fresh in <customer>: a model call wastes a step
MAX_REVIEW_RETRIES = 2          # how many times one turn's reply may be sent back to the model
EMPTY_REPLY_AR = "معلش، ممكن توضحلي أكتر تحب أساعدك في إيه؟"
GUARD_FALLBACK_AR = ("معلش، مش عاوز أقولك رقم قبل ما أتأكد منه من المصدر الرسمي. قولّي الوحدة أو المعلومة اللي "
                     "محتاجها بالظبط وأنا أجيبهالك.")
REPLY_TOOL = "reply"
MAX_SUGGESTIONS = 3
SUGGESTION_MAX_CHARS = 60


class ReplyArgs(BaseModel):
    """The model's answer to the customer (input of the `reply` tool)."""
    text: str = Field(description="Your message to the customer, in Egyptian Arabic.")
    awaiting_confirmation: bool = Field(
        default=False, description="true ONLY when this message asks the customer to confirm an action you "
                                   "proposed in this turn or the last one (a viewing, a reschedule, a "
                                   "cancellation, a ticket for a sales rep).")
    suggestions: list[str] = Field(
        default_factory=list,
        description="0-3 short buttons under your message: what the CUSTOMER would most likely say next, in their "
                    "voice and language, each under 40 characters (e.g. \"ورّيني خطط السداد\", \"قارن بينهم\", "
                    "\"احجزلي معاينة\"). Only next steps you can really do; no figures you didn't get from a tool. "
                    "Empty when awaiting_confirmation is true (the app shows confirm buttons) or nothing fits.")


def _reply_tool() -> BaseTool:
    async def _never_called(**_: Any) -> str:             # pragma: no cover - the graph reads the call, never runs it
        raise RuntimeError("reply is handled by the graph")

    return StructuredTool.from_function(
        coroutine=_never_called, name=REPLY_TOOL, args_schema=ReplyArgs,
        description="Send your message to the customer. Call it ALONE, after you have every tool result you need. "
                    "This is the only way to answer.")


REPLY = _reply_tool()


def clean_suggestions(raw: object) -> list[str]:
    """The model's quick replies, made safe to show: strings only, trimmed, no blanks, no repeats, short, at most 3."""
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        text = " ".join(item.split()) if isinstance(item, str) else ""
        if text and len(text) <= SUGGESTION_MAX_CHARS and text not in out:
            out.append(text)
    return out[:MAX_SUGGESTIONS]


def _error(code: str, detail: str) -> str:
    return json.dumps({"ok": False, "error": code, "detail": detail}, ensure_ascii=False)


def _reply_call(message: AIMessage) -> ToolCall | None:
    return next((c for c in message.tool_calls if c["name"] == REPLY_TOOL), None)


def _actions(message: AIMessage) -> list[ToolCall]:
    return [c for c in message.tool_calls if c["name"] != REPLY_TOOL]


def _open_ticket(ctx: TurnContext, name: str, args: dict[str, Any]) -> str | None:
    """The customer's open ticket for this handoff reason, as the tool result — or None (propose a new one)."""
    if name != "request_handoff" or ctx.profile is None:
        return None
    ticket = next((t for t in ctx.profile.open_tickets if t.reason.value == args.get("reason")), None)
    if ticket is None:
        return None
    return json.dumps({"ok": True, "status": "already_open", "ticket": ticket.model_dump(mode="json"),
                       "instruction": f"Nothing new was opened: request {ticket.code} for this is already open, and a "
                                      f"sales rep will contact the customer by {ticket.sla_due_at:%Y-%m-%d %H:%M} "
                                      "(Cairo). Tell the customer so — do not ask them to confirm anything."},
                      ensure_ascii=False)


def _proposed_this_turn(state: AgentState) -> bool:
    """Did any action come back `needs_confirmation` since the customer's last message?"""
    messages = state["messages"]
    starts = turn_starts(messages)
    since = messages[starts[-1]:] if starts else messages
    return any(isinstance(m, ToolMessage) and isinstance(out := parse_tool_content(m.content), dict)
               and out.get("status") == "needs_confirmation" for m in since)


def build_agent_graph(model: BaseChatModel, settings: AgentSettings,
                      checkpointer: BaseCheckpointSaver[Any] | None = None,
                      guard: ReplyGuard | None = None) -> CompiledStateGraph[Any, Any, Any, Any]:
    reply_guard = guard or ReplyGuard()                   # no echo judge: a customer-only figure is always refused

    async def load_context(state: AgentState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        """Fresh customer facts for this turn, from the CRM through the same token-bound tools."""
        ctx = runtime.context
        out = await ctx.tools.call("get_customer_profile", {})
        if "profile" not in out:
            raise DependencyUnavailable(reason="customer profile unavailable", detail=out.get("error"))
        ctx.profile = CustomerProfile.model_validate(out["profile"])
        turn = state.get("turn", 0) + 1
        return {"turn": turn, "pending_writes": expire(state.get("pending_writes", []), turn),
                "summary": state.get("summary", ""), "last_cards": state.get("last_cards", [])}

    async def agent(state: AgentState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        ctx = runtime.context
        assert ctx.profile is not None
        ctx.steps += 1
        last_step = ctx.steps >= settings.max_model_steps                # must answer with what it has
        block = render_context(ctx.profile, now=ctx.now, projects=ctx.projects, summary=state.get("summary", ""),
                               last_cards=state.get("last_cards", []), seen=state.get("seen_units", []),
                               turn=state.get("turn", 0), tour=ctx.spot)
        messages = model_input(block, model_view(state["messages"], settings.keep_turns))
        offered = [t for t in ctx.tools.tools if t.name not in CODE_ONLY_TOOLS]
        bound = model.bind_tools([*offered, REPLY], parallel_tool_calls=True,
                                 tool_choice=REPLY_TOOL if last_step else "required")
        reply = await bound.ainvoke(messages)
        if not isinstance(reply, AIMessage):
            reply = AIMessage(content=str(reply.content))
        if last_step and _actions(reply):                                # a model that ignored tool_choice
            ctx.notes.append("max_model_steps")
            kept = _reply_call(reply)
            reply = AIMessage(content=reply.content, id=reply.id, tool_calls=[kept] if kept else [])
        return {"messages": [reply]}

    def after_agent(state: AgentState) -> str:
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and _actions(last) else "review"

    async def tools(state: AgentState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        """Run the model's calls in parallel — except actions not yet confirmed, and calls over the turn limit."""
        ctx = runtime.context
        ai = state["messages"][-1]
        assert isinstance(ai, AIMessage)
        pending = state.get("pending_writes", [])
        turn = state.get("turn", 1)
        results: dict[str, str] = {}
        to_run: list[tuple[str, Any, dict[str, Any]]] = []
        for call in ai.tool_calls:
            call_id, name, args = call["id"] or "", call["name"], dict(call["args"])
            if name == REPLY_TOOL:                                       # sent together with actions: too early
                results[call_id] = _error("reply_not_sent", "Your reply was NOT sent: it came together with other "
                                                            "tool calls. Read their results, then call reply alone.")
                continue
            ctx.tool_calls += 1
            ctx.requested.append(name)
            tool = None if name in CODE_ONLY_TOOLS else ctx.tools.get(name)
            if ctx.tool_calls > settings.max_tool_calls:
                ctx.notes.append("max_tool_calls")
                results[call_id] = _error("turn_tool_limit", "Too many tool calls this turn. Answer with what "
                                                             "you have, or ask the customer to narrow it down.")
            elif tool is None:
                results[call_id] = _error("unknown_tool", f"There is no tool named {name}.")
            elif (existing := _open_ticket(ctx, name, args)) is not None:
                ctx.notes.append("ticket_already_open")
                results[call_id] = existing
            else:
                decision = decide(name, args, pending, turn)
                pending = decision.pending
                if decision.run:
                    to_run.append((call_id, tool, args))
                else:
                    results[call_id] = json.dumps(needs_confirmation(name, args), ensure_ascii=False)
        for call in ai.tool_calls:                                       # "بدوّرلك…" for what is really happening
            if call["name"] != REPLY_TOOL:
                ctx.status(call["name"])
        outputs = await asyncio.gather(*(tool.ainvoke(args) for _, tool, args in to_run))
        for (call_id, _, _), output in zip(to_run, outputs, strict=True):
            results[call_id] = str(output)
        messages = [ToolMessage(content=results[c["id"] or ""], tool_call_id=c["id"] or "", name=c["name"])
                    for c in ai.tool_calls]
        return {"messages": messages, "pending_writes": pending}

    async def review(state: AgentState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        """Check the reply against what actually happened; send it back once, or turn it into the plain answer."""
        ctx = runtime.context
        ai = state["messages"][-1]
        assert isinstance(ai, AIMessage)
        call = _reply_call(ai)
        args = dict(call["args"]) if call else {"text": ai.text}         # plain text: a model that skipped reply
        text, awaiting = str(args.get("text") or ""), bool(args.get("awaiting_confirmation"))
        suggestions = [] if awaiting else clean_suggestions(args.get("suggestions"))   # confirm buttons instead
        ctx.status(WRITING)
        problem: tuple[str, str] | None = None
        if awaiting and not state.get("pending_writes"):
            problem = ("confirmation_without_proposal",
                       "You ask the customer to confirm, but no action is registered, so their yes would change "
                       "nothing. Call the action's tool now with its exact arguments (it will NOT run yet; it only "
                       "registers the proposal), then reply again.")
        elif not awaiting and _proposed_this_turn(state):
            problem = ("unconfirmed_action_not_asked",
                       "An action came back needs_confirmation: NOTHING was done. Your reply must not say it was "
                       "done. Tell the customer exactly what you will do, ask them to confirm, and set "
                       "awaiting_confirmation=true. (If you decided not to propose it after all, say so.)")
        if problem is None:                                  # the figures and codes: from a tool, or not at all
            checked = "\n".join([text, *suggestions])        # the buttons say things too: same rule as the text
            findings = await reply_guard.review(checked, model_view(state["messages"], settings.keep_turns),
                                                ctx.profile, ctx.now, state.get("last_cards", []))
            if findings:
                problem = ("ungrounded_facts", feedback(findings))
                ctx.notes.extend(sorted({f"guard:{f.kind}" for f in findings}))
                log.info("reply_guard_findings", findings=[(f.kind, f.text) for f in findings])
        retries = ctx.notes.count("reply_sent_back")
        last_step = ctx.steps >= settings.max_model_steps
        if problem and call and retries < MAX_REVIEW_RETRIES and not last_step:
            ctx.notes.extend(["reply_sent_back", problem[0]])
            ctx.status(CHECKING)
            return {"messages": [ToolMessage(content=_error(*problem), tool_call_id=call["id"] or "",
                                             name=REPLY_TOOL)]}
        if problem and problem[0] == "ungrounded_facts":    # out of retries: this reply is never sent
            ctx.notes.append("guard_blocked")
            text, awaiting, suggestions = GUARD_FALLBACK_AR, False, []
        elif problem:
            ctx.notes.append(f"{problem[0]}_kept")
        ctx.awaiting_confirmation = awaiting
        ctx.suggestions = suggestions
        return {"messages": [AIMessage(content=text, id=ai.id)]}          # same id: replaces the tool-call message

    def after_review(state: AgentState) -> str:
        return "agent" if isinstance(state["messages"][-1], ToolMessage) else "finalize"

    async def finalize(state: AgentState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        """Cards = unit codes in the reply that a tool returned in this conversation; record NEW ones as SHOWN."""
        ctx = runtime.context
        reply = state["messages"][-1]
        update: dict[str, Any] = {}
        text = reply.text if isinstance(reply, AIMessage) else ""
        if not text.strip():
            ctx.notes.append("empty_reply")
            text = EMPTY_REPLY_AR
            ctx.awaiting_confirmation, ctx.suggestions = False, []
            update["messages"] = [AIMessage(content=text, id=reply.id)]
        known = codes_from_tool_contents(m.content for m in state["messages"] if is_evidence(m))
        if ctx.profile is not None:
            known |= {u.unit_code for u in ctx.profile.units}
        cards = [c for c in unit_codes_in(text) if c in known][:MAX_CARDS]
        ctx.cards = cards
        recorded = {u.unit_code for u in ctx.profile.units} if ctx.profile is not None else set()
        new = [c for c in cards if c not in recorded]            # an opinion already on file is never re-sent
        if cards:
            update["last_cards"] = cards
            seen = list(state.get("seen_units", []))
            already = {s["code"] for s in seen}
            fresh = [SeenUnit(code=c, turn=state.get("turn", 1)) for c in cards if c not in already]
            if fresh:
                update["seen_units"] = keep_seen([*seen, *fresh])
        if new:
            outcomes = await asyncio.gather(*(ctx.tools.call("record_unit_feedback", {
                "unit_code": c, "feedback": "shown", "reason": "none"}) for c in new), return_exceptions=True)
            if any(isinstance(o, BaseException) or not o.get("feedback") for o in outcomes):
                ctx.notes.append("shown_not_recorded")
        return update

    graph = StateGraph(AgentState, context_schema=TurnContext)
    graph.add_node("load_context", load_context)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools)
    graph.add_node("review", review)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "agent")
    graph.add_conditional_edges("agent", after_agent, ["tools", "review"])
    graph.add_edge("tools", "agent")
    graph.add_conditional_edges("review", after_review, ["agent", "finalize"])
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)


def recursion_limit(settings: AgentSettings) -> int:
    """Graph steps a turn may take: load + (agent + tools|review) per model step + finalize, with a margin."""
    return 2 * settings.max_model_steps + 8
