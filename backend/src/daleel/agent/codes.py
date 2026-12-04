"""Codes the agent may mention: units (A-019, or RR-001 in a project with its own prefix), bookings (B-4K9Q2M),
tickets (T-7F3K9Q).

These checks read OUR OWN outputs (the model's reply, the tools' JSON) — never the customer's text — so a fixed
pattern is a validation, not intent understanding. The formats are fixed by the database.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

# Boundaries are ASCII letters/digits only, NOT \b: Arabic glues prefixes to the next word ("وC-414", "لـE-309"),
# and since Arabic letters are word characters too, \b would see no boundary there and miss the code.
_START, _END = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"
UNIT_CODE = re.compile(_START + r"[A-Z]{1,3}-\d{3}" + _END)     # A-019, RR-001 (bookings / tickets: letters after -)
ANY_CODE = re.compile(_START + r"[A-Z]{1,3}-[A-Z0-9]{3,6}" + _END)   # unit, booking or ticket


def unit_codes_in(text: str) -> list[str]:
    """Unit codes in a text, in order of first appearance, without duplicates."""
    return list(dict.fromkeys(UNIT_CODE.findall(text)))


def codes_in_json(payload: Any) -> set[str]:
    """Every value of a `*code` key anywhere in a tool result (unit_code, booking code, ticket code...)."""
    found: set[str] = set()
    if isinstance(payload, dict):
        for key, value in payload.items():
            if (key == "code" or key.endswith("_code")) and isinstance(value, str):
                found.add(value.strip().upper())
            else:
                found |= codes_in_json(value)
    elif isinstance(payload, list | tuple):
        for value in payload:
            found |= codes_in_json(value)
    return found


def parse_tool_content(content: Any) -> Any:
    """A ToolMessage's content as JSON (our toolkit always sends JSON); {} when it isn't."""
    if isinstance(content, str):
        try:
            return json.loads(content)
        except ValueError:
            return {}
    return content if isinstance(content, dict | list) else {}


def codes_from_tool_contents(contents: Iterable[Any]) -> set[str]:
    found: set[str] = set()
    for content in contents:
        found |= codes_in_json(parse_tool_content(content))
    return found
