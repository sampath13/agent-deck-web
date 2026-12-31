"""Turn ``events.jsonl`` into the provider-neutral ``Thread``.

Each line is a JSON object ``{type, timestamp, data, agentId?}``. Lines that are not valid JSON
(a torn write at the end of a live file, say) are skipped rather than failing the whole thread.

Assumptions not yet checked against a real Copilot CLI (none is installed here):
* ``tool.execution_complete`` carries the tool output in ``data.result`` (a string, or a dict with
  ``content``) .
* ``subagent.started`` carries ``data.toolCallId`` (the tool call that launched it) and the
  subagent's own events carry the event-level ``agentId``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from app.models import Node, Subagent, Thread, ToolCall, Turn, Usage
from app.threadutil import clip_result, purpose_from


def _events(path: Path) -> Iterator[dict[str, Any]]:
    """Generator: yields one parsed event at a time, like ``IEnumerable`` with ``yield return``."""
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                yield event


def _data(event: dict[str, Any]) -> dict[str, Any]:
    data = event.get("data")
    return data if isinstance(data, dict) else {}


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _reasoning(data: dict[str, Any]) -> tuple[str, bool]:
    """Return (text, hidden). Hidden = something was recorded but only encrypted."""
    text = data.get("reasoningText")
    if isinstance(text, str) and text.strip():
        return text, False
    blocks = data.get("reasoningBlocks")
    if isinstance(blocks, dict):
        parts = [
            b["thinking"]
            for b in blocks.get("blocks", [])
            if isinstance(b, dict) and isinstance(b.get("thinking"), str) and b["thinking"].strip()
        ]
        if parts:
            return "\n\n".join(parts), False
    hidden = bool(data.get("reasoningOpaque") or blocks)
    return "", hidden


def _tool_call(request: dict[str, Any]) -> ToolCall:
    raw_args = request.get("arguments")
    args = raw_args if isinstance(raw_args, dict) else {}
    purpose = purpose_from(args)
    summary = request.get("intentionSummary") or request.get("toolTitle") or ""
    return ToolCall(
        id=str(request.get("toolCallId", "")),
        name=str(request.get("name", "")),
        purpose=purpose,
        summary=str(summary),
        arguments=args,
    )


def _result_text(data: dict[str, Any]) -> str:
    result = data.get("result")
    if isinstance(result, dict):
        result = result.get("content", result)
    if isinstance(result, str):
        return result
    return "" if result is None else json.dumps(result, ensure_ascii=False)


def parse_events(path: Path) -> Thread:
    thread = Thread(source="events")
    turns = thread.turns
    calls: dict[str, ToolCall] = {}
    sub_nodes: dict[str, list[Node]] = {}
    subagents: dict[str, Subagent] = {}
    models: list[str] = []

    for event in _events(path):
        etype = event.get("type")
        data = _data(event)
        agent_id = event.get("agentId") if isinstance(event.get("agentId"), str) else None

        if etype == "user.message" and agent_id is None:
            turns.append(
                Turn(user=str(data.get("content", "")), timestamp=str(event.get("timestamp", "")))
            )
        elif etype == "assistant.message":
            reasoning, hidden = _reasoning(data)
            requests = data.get("toolRequests")
            tool_calls = (
                [_tool_call(r) for r in requests if isinstance(r, dict)]
                if isinstance(requests, list)
                else []
            )
            content = data.get("content")
            content = content if isinstance(content, str) else ""
            if not (content.strip() or tool_calls or reasoning or hidden):
                continue  # nothing to show
            model = str(data.get("model", ""))
            if model and model not in models:
                models.append(model)
            node = Node(
                content=content,
                reasoning=reasoning,
                reasoning_hidden=hidden,
                model=model,
                tool_calls=tool_calls,
                agent_id=agent_id,
                timestamp=str(event.get("timestamp", "")),
            )
            for call in tool_calls:
                calls[call.id] = call
            if agent_id is not None:
                sub_nodes.setdefault(agent_id, []).append(node)
            else:
                if not turns:
                    turns.append(Turn(user=""))
                turns[-1].nodes.append(node)
        elif etype == "tool.execution_complete":
            finished = calls.get(str(data.get("toolCallId", "")))
            if finished is not None:
                clip_result(finished, _result_text(data))
                ok = data.get("success")
                finished.success = ok if isinstance(ok, bool) else True
        elif etype == "subagent.started":
            sid = agent_id or str(data.get("agentId", ""))
            if sid:
                subagents[sid] = Subagent(
                    id=sid,
                    name=str(data.get("agentDisplayName") or data.get("agentName") or ""),
                    model=str(data.get("model", "")),
                    tool_call_id=str(data.get("toolCallId", "")),
                )
        elif etype == "subagent.completed":
            sub = subagents.get(agent_id or str(data.get("agentId", "")))
            if sub is not None:
                sub.total_tokens = _int(data.get("totalTokens"))
                sub.total_tool_calls = _int(data.get("totalToolCalls"))
                sub.duration_ms = _int(data.get("durationMs"))
                sub.done = True
        elif etype == "session.usage_record":
            _add_usage(thread.usage, data)

    for sid, sub in subagents.items():
        launcher = calls.get(sub.tool_call_id)
        if launcher is not None:
            launcher.nested.extend(sub_nodes.pop(sid, []))
    thread.subagents = list(subagents.values())
    thread.models = models
    return thread


def _add_usage(usage: Usage, data: dict[str, Any]) -> None:
    raw = data.get("usage")
    u = raw if isinstance(raw, dict) else {}
    cu = data.get("copilotUsage")
    nano = _int(cu.get("totalNanoAiu")) if isinstance(cu, dict) else 0
    deltas = {
        "input_tokens": _int(u.get("inputTokens")),
        "output_tokens": _int(u.get("outputTokens")),
        "cache_read_tokens": _int(u.get("cacheReadTokens")),
        "cache_write_tokens": _int(u.get("cacheWriteTokens")),
        "cost_nano_aiu": nano,
    }
    model = str(data.get("model") or u.get("model") or "unknown")
    bucket = usage.by_model.setdefault(model, dict.fromkeys(deltas, 0))
    for key, value in deltas.items():
        setattr(usage, key, getattr(usage, key) + value)
        bucket[key] += value


def thread_from_turns(rows: list[dict[str, Any]]) -> Thread:
    """Fallback when a session has no ``events.jsonl``: build a plain thread from the store."""
    thread = Thread(source="turns")
    for row in rows:
        turn = Turn(user=str(row.get("user_message") or ""))
        reply = row.get("assistant_response")
        if isinstance(reply, str) and reply.strip():
            turn.nodes.append(Node(content=reply))
        thread.turns.append(turn)
    return thread
