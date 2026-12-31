"""Turn a Claude Code transcript (and its subagent transcripts) into the neutral ``Thread``.

Entry shape (documented by the Claude Agent SDK): one JSON object per line with ``type``
(``user`` / ``assistant`` / bookkeeping types), ``uuid``, ``parentUuid``, ``timestamp`` and
``message``. Assistant messages stream as several entries sharing ``message.id``, one content
block each; tool results come back as ``tool_result`` blocks inside *user* entries.

Known limit: entries are read in file order, so a conversation branch the user rewound away from
is still shown (the SDK follows ``parentUuid`` chains to hide it).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.models import Node, Subagent, Thread, ToolCall, Turn, Usage
from app.threadutil import clip_result, merge_usage, purpose_from

_USAGE_FIELDS = {
    "input_tokens": "input_tokens",
    "output_tokens": "output_tokens",
    "cache_read_tokens": "cache_read_input_tokens",
    "cache_write_tokens": "cache_creation_input_tokens",
}


# Claude appends a notification to the MAIN transcript when a background agent ends. The agent's id
# is the one in its transcript's file name. A status other than these means it is still going.
_NOTIFY_RE = re.compile(r"<task-id>([\w-]+)</task-id>.{0,400}?<status>(\w+)</status>")
_FINISHED = {"completed", "failed", "killed", "stopped", "cancelled", "error"}
# The tool result of an agent that was only LAUNCHED in the background: it proves nothing about it.
_ASYNC_LAUNCH = "Async agent launched"


def finished_agents(path: Path) -> set[str]:
    """Ids of background agents that the main transcript says have ended."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    if "<task-notification>" not in text:
        return set()
    return {agent for agent, status in _NOTIFY_RE.findall(text) if status in _FINISHED}


def _is_done(agent_id: str, launcher: ToolCall | None, ended: set[str]) -> bool:
    """Done if reported ended, or if its call returned a real (not just a launch) result."""
    if agent_id in ended:
        return True
    return (
        launcher is not None
        and launcher.result is not None
        and not launcher.result.startswith(_ASYNC_LAUNCH)
    )


def _iso_mtime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        return ""


def latest_subagent_mtime_ns(transcript: Path) -> int:
    """Newest modification time among this session's subagent transcripts (0 if there are none)."""
    root = transcript.with_suffix("") / "subagents"
    try:
        return max((p.stat().st_mtime_ns for p in root.rglob("agent-*.jsonl")), default=0)
    except OSError:
        return 0


def _entries(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                yield entry


def _visible(entry: dict[str, Any]) -> bool:
    return (
        entry.get("type") in ("user", "assistant")
        and not entry.get("isMeta")
        and not entry.get("isSidechain")
        and not entry.get("teamName")
        and isinstance(entry.get("message"), dict)
    )


def _blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return [b for b in content if isinstance(b, dict)]
    return []


def _result_text(block: dict[str, Any]) -> str:
    content = block.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str)
        )
    return ""


class _Builder:
    def __init__(self) -> None:
        self.thread = Thread(source="events")
        self.calls: dict[str, ToolCall] = {}
        self.models: list[str] = []
        self._last_message_id: str | None = None
        self._last_node: Node | None = None
        self._usage: dict[str, dict[str, Any]] = {}  # message id -> max usage seen

    def add(self, entry: dict[str, Any], agent_id: str | None = None) -> None:
        message = entry["message"]
        blocks = _blocks(message)
        if entry["type"] == "user":
            self._add_user(entry, blocks)
        else:
            self._add_assistant(message, blocks, agent_id, str(entry.get("timestamp", "")))

    def _add_user(self, entry: dict[str, Any], blocks: list[dict[str, Any]]) -> None:
        texts: list[str] = []
        for block in blocks:
            if block.get("type") == "tool_result":
                call = self.calls.get(str(block.get("tool_use_id", "")))
                if call is not None:
                    clip_result(call, _result_text(block))
                    call.success = block.get("is_error") is not True
            elif block.get("type") == "text" and isinstance(block.get("text"), str):
                texts.append(block["text"])
        text = "\n".join(t for t in texts if t.strip())
        self._last_message_id = None
        if text:
            self.thread.turns.append(Turn(user=text, timestamp=str(entry.get("timestamp", ""))))

    def _add_assistant(
        self,
        message: dict[str, Any],
        blocks: list[dict[str, Any]],
        agent_id: str | None,
        stamp: str = "",
    ) -> None:
        mid = message.get("id") if isinstance(message.get("id"), str) else None
        model = str(message.get("model") or "")
        # Streamed pieces of one message share an id: merge them into one node.
        if mid is not None and mid == self._last_message_id and self._last_node is not None:
            node = self._last_node
        else:
            node = Node(model=model, agent_id=agent_id, timestamp=stamp)
            self._last_node = None
        texts: list[str] = [node.content] if node.content else []
        reasoning: list[str] = [node.reasoning] if node.reasoning else []
        for block in blocks:
            kind = block.get("type")
            if kind == "text" and isinstance(block.get("text"), str) and block["text"].strip():
                texts.append(block["text"])
            elif kind == "thinking":
                thought = block.get("thinking")
                if isinstance(thought, str) and thought.strip():
                    reasoning.append(thought)
                else:
                    node.reasoning_hidden = True
            elif kind == "redacted_thinking":
                node.reasoning_hidden = True
            elif kind == "tool_use":
                raw = block.get("input")
                args = raw if isinstance(raw, dict) else {}
                call = ToolCall(
                    id=str(block.get("id", "")),
                    name=str(block.get("name", "")),
                    purpose=purpose_from(args),
                    arguments=args,
                )
                node.tool_calls.append(call)
                self.calls[call.id] = call
        node.content = "\n\n".join(texts)
        node.reasoning = "\n\n".join(reasoning)
        if model and not node.model:
            node.model = model
        if mid is not None:
            usage = message.get("usage")
            if isinstance(usage, dict):
                seen = self._usage.setdefault(mid, {"model": model or "unknown"})
                for key, source in _USAGE_FIELDS.items():
                    value = usage.get(source)
                    if isinstance(value, int) and not isinstance(value, bool):
                        seen[key] = max(seen.get(key, 0), value)
        if node.content.strip() or node.tool_calls or node.reasoning or node.reasoning_hidden:
            if model and model not in self.models and not model.startswith("<"):
                self.models.append(model)
            if self._last_node is not node and agent_id is None:
                if not self.thread.turns:
                    self.thread.turns.append(Turn(user=""))
                self.thread.turns[-1].nodes.append(node)
            self._last_node = node if agent_id is None else None
            self._last_message_id = mid if agent_id is None else None

    def usage(self) -> Usage:
        total = Usage()
        for seen in self._usage.values():
            bucket = total.by_model.setdefault(str(seen["model"]), dict.fromkeys(_USAGE_FIELDS, 0))
            for key in _USAGE_FIELDS:
                value = int(seen.get(key, 0))
                setattr(total, key, getattr(total, key) + value)
                bucket[key] += value
        return total


def _read_meta_sidecar(agent_file: Path) -> dict[str, Any]:
    sidecar = agent_file.with_name(agent_file.name[: -len(".jsonl")] + ".meta.json")
    try:
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def parse_transcript(path: Path) -> Thread:
    main = _Builder()
    for entry in _entries(path):
        if _visible(entry):
            main.add(entry)

    # Subagent transcripts live beside the session: <session id>/subagents/**/agent-<id>.jsonl,
    # and a .meta.json sidecar names the tool_use that launched each one.
    subagent_root = path.with_suffix("") / "subagents"
    ended = finished_agents(path)
    subagents: list[Subagent] = []
    extra_usage: list[Usage] = []
    if subagent_root.is_dir():
        for agent_file in sorted(subagent_root.rglob("agent-*.jsonl")):
            agent_id = agent_file.name[len("agent-") : -len(".jsonl")]
            sub = _Builder()
            # Subagent entries are flagged isSidechain in some versions: accept them here.
            for entry in _entries(agent_file):
                if entry.get("type") in ("user", "assistant") and isinstance(
                    entry.get("message"), dict
                ):
                    sub.add(entry, agent_id=None)
            nodes = [n for t in sub.thread.turns for n in t.nodes]
            meta = _read_meta_sidecar(agent_file)
            launcher = main.calls.get(str(meta.get("toolUseId", "")))
            if launcher is not None:
                launcher.nested.extend(nodes)
            usage = sub.usage()
            extra_usage.append(usage)
            subagents.append(
                Subagent(
                    id=agent_id,
                    name=str(meta.get("agentType") or meta.get("description") or ""),
                    model=sub.models[0] if sub.models else "",
                    tool_call_id=str(meta.get("toolUseId", "")),
                    total_tokens=usage.input_tokens + usage.output_tokens,
                    total_tool_calls=sum(len(n.tool_calls) for n in nodes),
                    done=_is_done(agent_id, launcher, ended),
                    last_activity=_iso_mtime(agent_file),
                )
            )

    thread = main.thread
    thread.usage = main.usage()
    for child_usage in extra_usage:  # roll every subagent's usage up into the session total
        merge_usage(thread.usage, child_usage)
    thread.models = main.models
    thread.subagents = subagents
    return thread
