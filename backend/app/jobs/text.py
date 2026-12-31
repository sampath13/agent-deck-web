"""Prompt templating and parsing the agent's answer."""

from __future__ import annotations

import json
import re
from typing import Any

_VAR_RE = re.compile(r"\{\{\s*([\w.-]+)\s*\}\}")
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def render(template: str, values: dict[str, Any]) -> str:
    """Replace ``{{name}}`` with ``values[name]``; unknown names are left visible, not blanked."""
    return _VAR_RE.sub(
        lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template
    )


def _first_json(text: str) -> Any:
    """The first decodable JSON array/object in ``text`` (prose around it is tolerated)."""
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch in "[{":
            try:
                value, _ = decoder.raw_decode(text[i:])
            except ValueError:
                continue
            return value
    raise ValueError("no JSON found in the answer")


def parse_items(answer: str, result_key: str = "items") -> list[dict[str, Any]]:
    """Parse the agent's last message into a list of objects.

    Accepts a bare array, an array inside a code fence, or prose around either. An object answer
    is unwrapped through ``result_key``.
    """
    fenced = _FENCE_RE.search(answer)
    value = _first_json(fenced.group(1) if fenced else answer)
    if isinstance(value, dict):
        value = value.get(result_key)
    if not isinstance(value, list) or not all(isinstance(i, dict) for i in value):
        raise ValueError("the answer is not a list of objects")
    return value
