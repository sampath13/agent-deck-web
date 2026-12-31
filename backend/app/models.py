"""Provider-neutral types shared by the core and every provider adapter.

C# note: a ``@dataclass(frozen=True, slots=True)`` is the closest thing to a C# ``record``:
it generates the constructor, equality and repr, and ``frozen`` makes instances immutable.
Python has no ``List<T>`` vs ``IReadOnlyList<T>`` split, so ``list[...]`` is used throughout.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

# Who holds a session right now. None = nobody. "web" = this app's own runtime. "cli" = any
# other process (terminal or IDE), which makes the session read-only in the web.
Owner = Literal["web", "cli"] | None


@dataclass(frozen=True, slots=True)
class Capabilities:
    steer: bool = False
    compact: bool = False
    switch_agent: bool = False
    context_tier: bool = False
    switch_effort: bool = False


@dataclass(frozen=True, slots=True)
class SessionRecord:
    """One row of the session list. Timestamps are ISO 8601 UTC strings."""

    provider: str
    id: str
    cwd: str
    repository: str
    branch: str
    title: str
    created_at: str
    updated_at: str
    source_mtime: int  # mtime_ns of the file we read; the indexer compares it to skip unchanged


@dataclass(frozen=True, slots=True)
class Status:
    live: bool = False
    working: bool = False
    owner: Owner = None
    holder: str = ""  # when owner is "cli": which process, so the person can find and exit it


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    purpose: str = ""  # the model's own reason (arguments.description / intent / reason)
    summary: str = ""  # auto summary (intentionSummary, else toolTitle)
    arguments: dict[str, Any] = field(default_factory=dict)
    result: str | None = None
    result_truncated: int = 0  # number of characters cut from the result, 0 = not clipped
    success: bool | None = (
        None  # outcome once a result is in: True worked, False failed, None unknown
    )
    nested: list[Node] = field(default_factory=list)  # a subagent's messages, if this launched one


@dataclass(slots=True)
class Node:
    """One assistant message: text, optional reasoning, tool calls."""

    content: str = ""
    reasoning: str = ""
    reasoning_hidden: bool = False  # reasoning existed but was recorded encrypted only
    model: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    agent_id: str | None = None
    timestamp: str = ""  # when the reply was written (ISO 8601, as the provider recorded it)


@dataclass(slots=True)
class Turn:
    user: str
    timestamp: str = ""
    nodes: list[Node] = field(default_factory=list)


@dataclass(slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_nano_aiu: int = 0
    by_model: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass(slots=True)
class Subagent:
    id: str
    name: str = ""
    model: str = ""
    tool_call_id: str = ""
    total_tokens: int = 0
    total_tool_calls: int = 0
    duration_ms: int = 0
    done: bool = False  # finished (completed, failed or stopped); False = still running or unknown
    last_activity: str = ""  # ISO time of the subagent's last recorded activity, if known


@dataclass(slots=True)
class Thread:
    turns: list[Turn] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    subagents: list[Subagent] = field(default_factory=list)
    source: Literal["events", "turns", "none"] = "none"
    # Provider-specific extras that the detail view shows when present.
    files: list[dict[str, Any]] = field(default_factory=list)
    refs: list[dict[str, Any]] = field(default_factory=list)
    checkpoints: list[dict[str, Any]] = field(default_factory=list)


# --- Control types: part of the contract now, used from milestone 4 ---


@dataclass(frozen=True, slots=True)
class Catalog:
    models: list[dict[str, Any]] = field(default_factory=list)
    agents: list[dict[str, Any]] = field(default_factory=list)
    prompts: list[dict[str, Any]] = field(default_factory=list)
    skills: list[dict[str, Any]] = field(default_factory=list)
    # Per setting ("model", "effort", "tier"): can it change on a running session? Built with
    # ``app.catalog_settings``. Empty means "unspecified": clients treat all as changeable.
    settings: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class NewSession:
    cwd: str
    session_id: str = ""  # chosen by the core so the UI knows the id before startup finishes
    model: str = ""
    name: str = ""
    prompt: str = ""
    effort: str = ""
    tier: str = ""
    agent: str = ""
    mode: str = "manual"


@dataclass(frozen=True, slots=True)
class SendOptions:
    steer: bool = False
    model: str = ""
    effort: str = ""
    tier: str = ""
    agent: str = ""
    compact: bool = False


@dataclass(frozen=True, slots=True)
class JobRun:
    name: str
    prompt: str
    model: str
    cwd: str
    allow: list[str] = field(default_factory=list)
    effort: str = ""
    timeout_seconds: int = 240
    # The provider adds each MCP tool it turned down, as "server/tool", so it can be shown.
    refused: set[str] = field(default_factory=set)


# --- Permission cards ---

Decision = Literal["allow", "allow-session", "deny"]


@dataclass(frozen=True, slots=True)
class PermissionAsk:
    """What a provider hands the core when its agent wants to run something."""

    kind: Literal["shell", "write", "other"]
    argument: str  # the command (shell), the file (write), or a short description (other)
    intention: str = ""
    tool_call_id: str = ""
    managed_approval_required: bool = False
    sandbox_bypass: bool = False
    session_option: str | None = (
        None  # label of an "allow for session" choice, if the runtime has one
    )
    detail: str = ""
