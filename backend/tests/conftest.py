"""Shared fixtures. Everything is synthetic and lives in pytest's ``tmp_path``.

C# note: a pytest *fixture* is like an xUnit class fixture / constructor injection: a test just
names the fixture as a parameter and pytest builds it. ``tmp_path`` is built in and gives each
test its own empty folder, so no test can touch the real ``~/.copilot`` or ``~/.claude``.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

SID_EVENTS = "aaaaaaaa-0000-4000-8000-000000000001"  # has events.jsonl
SID_TURNS = "bbbbbbbb-0000-4000-8000-000000000002"  # store rows only, no events.jsonl


def write_events(path: Path, events: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event) + "\n")


def ev(etype: str, data: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    return {"type": etype, "timestamp": "2025-01-02T03:04:05Z", "data": data or {}, **extra}


SAMPLE_EVENTS: list[dict[str, Any]] = [
    ev("user.message", {"content": "list the demo files"}),
    ev(
        "assistant.message",
        {
            "content": "Looking.",
            "model": "demo-model",
            "reasoningText": "I should list the folder.",
            "toolRequests": [
                {
                    "toolCallId": "t1",
                    "name": "shell",
                    "arguments": {"command": "ls", "description": "List the folder"},
                    "intentionSummary": "List files",
                },
                {"toolCallId": "t2", "name": "task", "arguments": {}, "toolTitle": "Run helper"},
            ],
        },
    ),
    ev("tool.execution_start", {"toolCallId": "t1", "toolName": "shell"}),
    ev("tool.execution_complete", {"toolCallId": "t1", "result": "a.txt\nb.txt"}),
    ev(
        "subagent.started",
        {"toolCallId": "t2", "agentName": "helper", "model": "demo-small"},
        agentId="sub1",
    ),
    ev("assistant.message", {"content": "helper says hi", "model": "demo-small"}, agentId="sub1"),
    ev(
        "subagent.completed",
        {"totalTokens": 7, "totalToolCalls": 1, "durationMs": 50},
        agentId="sub1",
    ),
    ev("assistant.message", {"content": "", "reasoningOpaque": "ZW5jcnlwdGVk"}),
    ev("assistant.message", {"content": ""}),  # empty: must be dropped
    ev("assistant.message", {"content": "Done."}),
    ev(
        "session.usage_record",
        {
            "model": "demo-model",
            "usage": {
                "inputTokens": 10,
                "outputTokens": 5,
                "cacheReadTokens": 2,
                "cacheWriteTokens": 1,
            },
            "copilotUsage": {"totalNanoAiu": 3_000_000_000},
        },
    ),
]


def build_copilot_home(home: Path) -> Path:
    """A synthetic Copilot data folder (also used by the browser test server)."""
    home.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(home / "session-store.db")
    conn.executescript(
        """
        CREATE TABLE sessions (id TEXT, cwd TEXT, repository TEXT, branch TEXT,
                               summary TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE turns (session_id TEXT, turn_index INTEGER,
                            user_message TEXT, assistant_response TEXT);
        CREATE TABLE session_files (session_id TEXT, file_path TEXT);
        CREATE TABLE session_refs (session_id TEXT, ref_type TEXT, ref_value TEXT);
        CREATE TABLE checkpoints (session_id TEXT, title TEXT);
        """
    )
    conn.executemany(
        "INSERT INTO sessions VALUES (?,?,?,?,?,?,?)",
        [
            (
                SID_EVENTS,
                "/work/demo",
                "demo/repo",
                "main",
                "Demo session",
                "2025-01-02 03:04:05",
                "2025-01-02T04:00:00.123Z",
            ),
            (
                SID_TURNS,
                "/work/other",
                "demo/other",
                "dev",
                "Store only",
                "2025-02-01 00:00:00",
                "2025-02-01 01:00:00",
            ),
        ],
    )
    conn.execute("INSERT INTO turns VALUES (?,?,?,?)", (SID_TURNS, 0, "hello", "hi there"))
    conn.execute("INSERT INTO session_files VALUES (?,?)", (SID_EVENTS, "src/demo.py"))
    conn.commit()
    conn.close()
    write_events(home / "session-state" / SID_EVENTS / "events.jsonl", SAMPLE_EVENTS)
    return home


@pytest.fixture
def copilot_home(tmp_path: Path) -> Path:
    return build_copilot_home(tmp_path / "copilot-home")


# --- synthetic Claude Code home -------------------------------------------------------------
SID_C1 = "11111111-1111-4111-8111-111111111111"  # rich conversation + a subagent
SID_C2 = "22222222-2222-4222-8222-222222222222"  # has an aiTitle
SID_C_META = "33333333-3333-4333-8333-333333333333"  # metadata only: must not be listed
SID_C_SIDE = "44444444-4444-4444-8444-444444444444"  # sidechain: must not be listed


def cl(etype: str, message: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "type": etype,
        "timestamp": "2025-03-04T05:06:07.000Z",
        "cwd": "/work/claude-demo",
        "gitBranch": "feature/x",
        **extra,
    }
    if message is not None:
        entry["message"] = message
    return entry


def assistant(mid: str, *blocks: dict[str, Any], **usage: int) -> dict[str, Any]:
    msg: dict[str, Any] = {
        "id": mid,
        "role": "assistant",
        "model": "claude-demo-1",
        "content": list(blocks),
    }
    if usage:
        msg["usage"] = usage
    return cl("assistant", msg, uuid=f"u-{mid}-{len(blocks)}-{id(blocks)}")


CLAUDE_MAIN: list[dict[str, Any]] = [
    cl("permission-mode"),  # bookkeeping line, ignored
    cl("user", {"role": "user", "content": "<command-name>/init</command-name>"}, isMeta=True),
    cl("user", {"role": "user", "content": "Find the demo files please"}),
    assistant(
        "m1",
        {"type": "thinking", "thinking": "", "signature": "c2ln"},
        input_tokens=10,
        output_tokens=1,
    ),
    assistant("m1", {"type": "text", "text": "Looking now."}, input_tokens=10, output_tokens=4),
    assistant(
        "m1",
        {
            "type": "tool_use",
            "id": "tu1",
            "name": "Bash",
            "input": {"command": "ls", "description": "List the folder"},
        },
        input_tokens=10,
        output_tokens=9,
        cache_read_input_tokens=3,
        cache_creation_input_tokens=2,
    ),
    cl(
        "user",
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "tu1", "content": "a.txt\nb.txt"}],
        },
    ),
    assistant(
        "m2",
        {"type": "tool_use", "id": "tu2", "name": "Agent", "input": {"description": "Dig deeper"}},
        input_tokens=5,
        output_tokens=2,
    ),
    cl(
        "user",
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "tu2",
                    "content": [{"type": "text", "text": "sub done"}],
                }
            ],
        },
    ),
    assistant("m3", {"type": "text", "text": "All done."}, input_tokens=7, output_tokens=3),
    cl("user", {"role": "user", "content": "side chatter"}, isSidechain=True),
]

CLAUDE_SUB: list[dict[str, Any]] = [
    cl("user", {"role": "user", "content": "Dig deeper"}),
    assistant(
        "s1", {"type": "text", "text": "found it in the subagent"}, input_tokens=2, output_tokens=2
    ),
]


def build_claude_home(home: Path) -> Path:
    """A synthetic Claude Code data folder (also used by the browser test server)."""
    import json as _json

    project = home / "projects" / "-work-claude-demo"
    write_events(project / f"{SID_C1}.jsonl", CLAUDE_MAIN)
    sub = project / SID_C1 / "subagents"
    write_events(sub / "agent-abc123.jsonl", CLAUDE_SUB)
    (sub / "agent-abc123.meta.json").write_text(
        _json.dumps({"toolUseId": "tu2", "agentType": "explorer"})
    )
    write_events(
        project / f"{SID_C2}.jsonl",
        [
            cl("user", {"role": "user", "content": "first words"}),
            cl("ai-title", aiTitle="A tidy title"),
        ],
    )
    write_events(project / f"{SID_C_META}.jsonl", [cl("permission-mode")])
    write_events(
        project / f"{SID_C_SIDE}.jsonl",
        [cl("user", {"role": "user", "content": "x"}, isSidechain=True)],
    )
    (home / "sessions").mkdir(parents=True, exist_ok=True)
    return home


@pytest.fixture
def claude_home(tmp_path: Path) -> Path:
    return build_claude_home(tmp_path / "claude-home")
