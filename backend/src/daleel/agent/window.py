"""What the model sees of the conversation, and what gets compacted.

Rules (each one protects against a real failure):
  * cut ONLY where a customer message starts: OpenAI rejects a request with a tool result whose call was cut off,
    or a tool call without its result;
  * full tool results only for the current and the previous turn; older ones become a one-line stub with the
    codes they returned. A price from an hour ago is no longer on the table, so the model must call the tool
    again (and the guard only accepts numbers that are on the table);
  * anything half-finished (a turn that crashed mid-way) is dropped from the view instead of breaking the request.
"""
from __future__ import annotations

from collections.abc import Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from daleel.agent.codes import codes_in_json, parse_tool_content

STUB_MAX_CODES = 9


def turn_starts(messages: Sequence[BaseMessage]) -> list[int]:
    """Index of every customer message (a turn starts there)."""
    #هابقي عاوز اعرف فين حدود كل تيرن علشان اعرف اقطع فين
    return [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]


def sanitize(messages: Sequence[BaseMessage]) -> list[BaseMessage]:
    """Drop tool calls without all their results, and results without their call (crash leftovers)."""
    out: list[BaseMessage] = []
    i = 0
    while i < len(messages):
        m = messages[i]
        if isinstance(m, AIMessage) and m.tool_calls:
            wanted = {c["id"] for c in m.tool_calls}
            j = i + 1
            answers: list[BaseMessage] = []
            while j < len(messages) and isinstance(messages[j], ToolMessage):
                answers.append(messages[j])
                j += 1
            answered = {a.tool_call_id for a in answers if isinstance(a, ToolMessage)}
            if answered == wanted:
                out.append(m)
                out.extend(answers)
            i = j
            continue
        if not isinstance(m, ToolMessage):                       # an orphan result is skipped
            out.append(m)
        i += 1
    return out


def stub(message: ToolMessage) -> ToolMessage:
    """An old tool result reduced to which tool it was and the codes it returned."""
    codes = sorted(codes_in_json(parse_tool_content(message.content)))[:STUB_MAX_CODES]
    listed = f" → {', '.join(codes)}" if codes else ""
    return ToolMessage(content=f"[earlier {message.name or 'tool'} result{listed}. Call the tool again for any "
                               "number or detail.]", tool_call_id=message.tool_call_id, name=message.name,
                       id=message.id)


def model_view(messages: Sequence[BaseMessage], keep_turns: int) -> list[BaseMessage]:
    """The last `keep_turns` turns, older tool results stubbed, crash leftovers removed."""
    starts = turn_starts(messages)
    window = list(messages[starts[-keep_turns]:]) if len(starts) > keep_turns else list(messages)
    window_starts = turn_starts(window)
    full_from = window_starts[-2] if len(window_starts) >= 2 else 0          # current + previous turn
    view = [stub(m) if isinstance(m, ToolMessage) and i < full_from else m for i, m in enumerate(window)]
    return sanitize(view)


def compaction_split(messages: Sequence[BaseMessage], keep_turns: int,
                     compact_after: int) -> list[BaseMessage]:
    """Messages to summarise and remove: everything before the last `keep_turns` turns, once there are more than
    `compact_after` turns ([] otherwise). Removing by whole turns keeps every tool call with its result."""
    starts = turn_starts(messages)
    if len(starts) <= compact_after:
        return []
    return list(messages[: starts[-keep_turns]])


def transcript(messages: Sequence[BaseMessage]) -> str:
    """Customer / assistant lines for the summariser. Tool results are left out: their numbers must not travel."""
    lines: list[str] = []
    for m in messages:
        if isinstance(m, HumanMessage):
            lines.append(f"العميل: {m.text.strip()}")
        elif isinstance(m, AIMessage):
            if m.text.strip():
                lines.append(f"المساعد: {m.text.strip()}")
            for call in m.tool_calls:
                lines.append(f"(استخدم {call['name']})")
    return "\n".join(lines)
