"""Whole-session statistics, provider-neutral. Subagent work is rolled up into the totals."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from app.models import Node, Thread


@dataclass(slots=True)
class SessionStats:
    turns: int = 0
    messages: int = 0  # assistant messages, subagents' included
    tool_calls: int = 0  # every tool call, subagents' included
    tools: dict[str, int] = field(default_factory=dict)  # by tool name, most used first
    subagents: int = 0
    subagent_messages: int = 0
    subagent_tool_calls: int = 0
    models: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_nano_aiu: int = 0
    by_model: dict[str, dict[str, int]] = field(default_factory=dict)
    model_calls: dict[str, int] = field(default_factory=dict)  # assistant messages per model
    duration_seconds: int | None = None  # first to last activity, when the provider knows both


def _walk(nodes: list[Node], depth: int = 0):  # type: ignore[no-untyped-def]
    """Yield ``(node, depth)`` for every node, descending into subagent replies."""
    for node in nodes:
        yield node, depth
        for call in node.tool_calls:
            yield from _walk(call.nested, depth + 1)


def _seconds_between(start: str, end: str) -> int | None:
    try:
        a = datetime.fromisoformat(start.replace("Z", "+00:00"))
        b = datetime.fromisoformat(end.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0, int((b - a).total_seconds()))


def compute_stats(thread: Thread, created_at: str = "", updated_at: str = "") -> dict[str, Any]:
    stats = SessionStats(
        turns=len(thread.turns), subagents=len(thread.subagents), models=list(thread.models)
    )
    tools: Counter[str] = Counter()
    model_calls: Counter[str] = Counter()
    models = list(thread.models)
    for turn in thread.turns:
        for node, depth in _walk(turn.nodes):
            stats.messages += 1
            if node.model:
                model_calls[node.model] += 1
            if depth:
                stats.subagent_messages += 1
            if node.model and node.model not in models and not node.model.startswith("<"):
                models.append(node.model)
            for call in node.tool_calls:
                tools[call.name] += 1
                stats.tool_calls += 1
                if depth:
                    stats.subagent_tool_calls += 1
    u = thread.usage
    stats.input_tokens, stats.output_tokens = u.input_tokens, u.output_tokens
    stats.cache_read_tokens, stats.cache_write_tokens = u.cache_read_tokens, u.cache_write_tokens
    stats.cost_nano_aiu, stats.by_model = (
        u.cost_nano_aiu,
        {m: dict(c) for m, c in u.by_model.items()},
    )
    stats.models = models
    stats.tools = dict(tools.most_common())
    stats.model_calls = dict(model_calls)
    if created_at and updated_at:
        stats.duration_seconds = _seconds_between(created_at, updated_at)
    return asdict(stats)
