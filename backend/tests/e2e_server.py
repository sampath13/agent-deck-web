"""A test server for the browser (headless Edge) tests. Synthetic data only, in a temp folder.

Run: ``python tests/e2e_server.py <port>``. It serves the built frontend with:
* Copilot and Claude providers over synthetic homes (one session is "held by a terminal"),
* a scripted ``fake`` provider that asks to ``git push`` (a permission card) on each prompt.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import create_app  # noqa: E402
from app.models import (  # noqa: E402
    Catalog,
    JobRun,
    NewSession,
    SendOptions,
    SessionRecord,
    Status,
    Thread,
    Turn,
)
from app.providers.base import ControlledSession, PermissionGate  # noqa: E402
from app.providers.claude import ClaudeProvider  # noqa: E402
from app.providers.copilot import CopilotProvider  # noqa: E402
from tests.conftest import (  # noqa: E402
    SID_EVENTS,
    assistant,
    build_claude_home,
    build_copilot_home,
    cl,
    write_events,
)
from tests.fakes import FakeControlled, FakeProvider  # noqa: E402

FAKE_SID = "fafafafa-0000-4000-8000-000000000001"
SID_WRITES = "55555555-5555-4555-8555-555555555555"  # writes files and calls an outside system
SID_LONG_LIVE = "66666666-6666-4666-8666-666666666666"  # long, and held by a (fake) live terminal
SID_LONG_IDLE = "77777777-7777-4777-8777-777777777777"  # long, and idle
SID_LONG_TITLE = "88888888-8888-4888-8888-888888888888"  # long, with a title far over two lines
PROJECT = "-work-claude-demo"
LONG_PURPOSE = (
    "Read the project notes and then compare every section against the current release checklist, "
    "taking care to note any step that was renamed, merged or removed since the last release " * 2
)
FAIL_NAME = "fail-to-start"  # a session with this Name fails to start
SLOW_NAME = "slow-to-start"  # ... and this one takes SLOW_START_S seconds
SLOW_START_S = 4.0

JOB_CONFIG = {
    "title": "Work items",
    "provider": "fake",
    "prompt_file": "work-items.prompt.md",
    "refresh_minutes": 30,
    "vars": {"site": "tracker.example.com"},
    "allow": ["mcp:tracker/tracker-search"],
    "groups": [
        {"id": "inflight", "label": "In flight"},
        {"id": "todo", "label": "Yet to work"},
        {"id": "done", "label": "Done"},
    ],
    "rules": [
        {"group": "inflight", "status": ["In Progress"]},
        {"group": "done", "status_category": ["Done"]},
    ],
    "default_group": "todo",
    "sort": {"field": "updated", "descending": True},
    "subgroup": {
        "id_field": "parent", "title_field": "parent_title", "type_field": "parent_type",
        "stop_type": "Epic", "self_when_type": "Epic", "drop_empty_self": True, "hide_self": True,
        "none_label": "No epic",
    },
    "filters": [{"field": "priority", "label": "Priority"}],
    "columns": [
        {"field": "key", "label": "Key", "link": True},
        {"field": "title", "label": "Title"},
        {"field": "priority", "label": "Priority"},
        {"field": "updated", "label": "Updated", "kind": "datetime"},
    ],
    "ui": {
        "item_url": "https://{{site}}/browse/{{key}}",
        "story_line": "- {{key}}: {{title}} [{{status}}] {{url}}",
        "message_template": "{{instruction}}\n\nItems:\n{{stories}}",
        "default_cwd": "/tmp",
    },
}  # fmt: skip


def _item(key: str, title: str, status: str, updated: str, **extra: str) -> dict[str, str]:
    return {"key": key, "title": title, "status": status, "updated": updated, **extra}


_EPIC = {"parent": "WI-9", "parent_title": "Auth epic", "parent_type": "Epic"}
JOB_ITEMS = [
    _item("WI-9", "Auth epic", "Backlog", "2025-01-01T00:00:00Z", type="Epic"),
    _item("WI-1", "Fix login", "In Progress", "2025-01-02T10:00:00Z", priority="High", **_EPIC),
    _item("WI-2", "Add export", "Backlog", "2025-01-03T10:00:00Z", priority="Medium", **_EPIC),
    _item(
        "WI-3",
        "Write docs",
        "Closed",
        "2025-01-04T10:00:00Z",
        priority="Low",
        status_category="Done",
    ),
]


def _chosen(options: SendOptions) -> str:
    """The per-message settings that were sent, e.g. ``model=m-large effort=high`` (none: empty)."""
    pairs = (("model", options.model), ("effort", options.effort), ("tier", options.tier))
    return " ".join(f"{key}={value}" for key, value in pairs if value)


class ScriptedControlled(FakeControlled):
    """On every prompt: work, ask to ``git push`` (a protected card), then finish."""

    async def send(self, prompt: str, options: SendOptions) -> None:
        self.sent.append((prompt, options))
        asyncio.create_task(self._script(prompt, options))

    async def _script(self, prompt: str, options: SendOptions) -> None:
        from app.models import PermissionAsk

        self.gate.emit({"event": "turn.start", "working": True})
        await self.gate.ask(
            PermissionAsk(
                kind="shell",
                argument="git push origin main",
                intention=f"publish [{_chosen(options)}]",  # lets a browser test see what was sent
            )
        )
        self.gate.emit({"event": "turn.end", "working": False})


class ScriptedProvider(FakeProvider):
    id = "fake"

    def status(self, sid: str) -> Status:
        """A file ``terminal-grabs-<id>`` in E2E_ROOT simulates a terminal opening the session."""
        flag = Path(os.environ.get("E2E_ROOT", "")) / f"terminal-grabs-{sid}"
        if os.environ.get("E2E_ROOT") and flag.exists():
            return Status(
                live=True, owner="cli", holder="terminal ttys042 · pid 4242 · running 1 min"
            )
        return super().status(sid)

    def scan(self, known: dict[str, int]) -> Iterable[SessionRecord]:
        yield SessionRecord("fake", FAKE_SID, "/work/fake", "demo/fake", "main", "Scripted session",
                            "2025-05-01T00:00:00Z", "2025-05-01T00:00:00Z", 1)  # fmt: skip

    async def run_once(self, job: JobRun) -> str:
        return json.dumps(JOB_ITEMS)

    async def catalog(self, cwd: str) -> Catalog:
        models: list[dict[str, Any]] = [
            {"id": "m-small", "name": "Small and fast", "efforts": ["low", "high"]},
            {
                "id": "m-large",
                "name": "Large and careful",
                "tiers": [{"id": "long_context", "name": "Long context"}],
            },
        ]
        return Catalog(
            models=models,
            prompts=[
                {
                    "name": "fix-bug",
                    "description": "Fix a bug",
                    "body": "Please find and fix the bug.",
                    "source": "user",
                },
                {
                    "name": "write-docs",
                    "description": "Document it",
                    "body": "Write the docs.",
                    "source": "project",
                },
            ],
            skills=[
                {
                    "name": "pdf",
                    "command": "/pdf",
                    "description": "Work with PDFs",
                    "invocable": True,
                    "source": "user",
                }
            ],
            agents=[{"name": "reviewer", "description": "Reviews code", "source": "user"}],
        )

    def session_ids(self) -> set[str]:
        return {FAKE_SID}

    def thread(self, sid: str) -> Thread:
        if sid != FAKE_SID:  # a session made from + New has no messages yet
            return Thread()
        return Thread(turns=[Turn(user="scripted hello")], source="events")

    async def create(self, spec: NewSession, gate: PermissionGate) -> ControlledSession:
        """The session Name picks the start-up behaviour, so a browser test can ask for it."""
        if spec.name == FAIL_NAME:
            raise RuntimeError(
                "Claude Code not found at: /synthetic/bin/claude "
                "(ANTHROPIC_API_KEY=sk-leak-1234567890)"
            )
        if spec.name == SLOW_NAME:
            await asyncio.sleep(SLOW_START_S)
        controlled = await super().create(spec, gate)
        self.owner = None  # one shared flag: sessions made here must not look 'held' for FAKE_SID
        return controlled

    async def take_over(self, sid: str, gate: PermissionGate) -> ControlledSession:
        controlled = ScriptedControlled(sid, gate, self)
        self.created.append(controlled)
        self.owner = "web"
        return controlled


def _stub_picker(root: Path):  # type: ignore[no-untyped-def]
    """Stands in for the native Finder dialog (there is no screen in the browser tests)."""

    async def pick() -> str | None:
        return str(root)

    return pick


def _result(tool_id: str, text: str) -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": tool_id, "content": text}
    return cl("user", {"role": "user", "content": [block]})


def _use(mid: str, tool_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    block = {"type": "tool_use", "id": tool_id, "name": name, "input": args}
    return assistant(mid, block, input_tokens=5, output_tokens=2)


def write_extra_claude_sessions(claude: Path) -> Path:
    """Sessions the browser tests need on top of the shared fixtures."""
    folder = claude / "projects" / PROJECT
    writes = [
        cl("user", {"role": "user", "content": "Update the config and file a ticket"}),
        _use(
            "w0", "w-long", "Read", {"file_path": "/work/app/notes.md", "description": LONG_PURPOSE}
        ),
        _result("w-long", "ok"),
        _use("w1", "w-write", "Write", {"file_path": "/work/app/new_module.py", "content": "x"}),
        _result("w-write", "File created successfully at: /work/app/new_module.py"),
        _use("w2", "w-edit", "Edit", {"file_path": "/work/app/main.py"}),
        _result("w-edit", "The file /work/app/main.py has been updated."),
        _use("w3", "w-sh1", "Bash", {"command": "echo x > notes.txt", "description": "note"}),
        _result("w-sh1", ""),
        _use("w4", "w-sh2", "Bash", {"command": "git push origin main", "description": "publish"}),
        _result("w-sh2", "ok"),
        _use("w5", "w-mcp1", "mcp__tracker__createIssue", {"summary": "Fix login"}),
        _result("w-mcp1", "KEY-1 created"),
        _use("w6", "w-mcp2", "mcp__tracker__getIssue", {"key": "KEY-1"}),
        _result("w-mcp2", "found"),
        assistant("w7", {"type": "text", "text": "All filed."}),
    ]
    write_events(folder / f"{SID_WRITES}.jsonl", writes)
    long_job = [cl("user", {"role": "user", "content": "A long running job"})]
    for n in range(1, 61):
        long_job.append(assistant(f"L{n}", {"type": "text", "text": f"Step {n} of 60 is done."}))
    # Two background agents under the live session: one still running, one reported finished.
    launched = "Async agent launched successfully. The agent is working in the background."
    note = (
        "<task-notification>\n<task-id>agentdone</task-id>\n"
        "<status>completed</status>\n</task-notification>"
    )
    agents = [
        _use("bg1", "t-run", "Agent", {"description": "Watch the build"}),
        _result("t-run", launched),
        _use("bg2", "t-done", "Agent", {"description": "Check the docs"}),
        _result("t-done", launched),
        cl("user", {"role": "user", "content": note}),
    ]
    write_events(folder / f"{SID_LONG_LIVE}.jsonl", long_job + agents)
    sub_dir = folder / SID_LONG_LIVE / "subagents"
    for agent_id, tool_id, kind in (
        ("agentrun", "t-run", "builder"),
        ("agentdone", "t-done", "writer"),
    ):
        task = cl("user", {"role": "user", "content": f"task for {kind}"})
        write_events(
            sub_dir / f"agent-{agent_id}.jsonl",
            [task, assistant(f"s-{agent_id}", {"type": "text", "text": f"{kind} is on it"})],
        )
        (sub_dir / f"agent-{agent_id}.meta.json").write_text(
            json.dumps({"toolUseId": tool_id, "agentType": kind})
        )
    write_events(folder / f"{SID_LONG_IDLE}.jsonl", long_job)
    long_title = " ".join(
        ["Reconcile the quarterly ledger exports against the archived invoices"] * 4
    )
    write_events(
        folder / f"{SID_LONG_TITLE}.jsonl",
        [*long_job, cl("custom-title", customTitle=long_title)],
    )
    # pid 1 is alive and never our child, so this session counts as held by a live terminal.
    status = {"pid": 1, "sessionId": SID_LONG_LIVE, "status": "busy", "version": "2.1.358"}
    (claude / "sessions" / "1.json").write_text(json.dumps(status))
    return folder / f"{SID_LONG_LIVE}.jsonl"


def main(port: int) -> None:
    root = Path(os.environ.get("E2E_ROOT") or tempfile.mkdtemp(prefix="agent-ui-e2e-"))
    copilot = build_copilot_home(root / "copilot")
    # A second Copilot session held by a "terminal" (pid 1 is alive and never our child).
    (copilot / "session-state" / SID_EVENTS / "inuse.1.lock").write_text("")
    # Ten minutes old: held and open (live), but not writing right now (so not "working").
    stamp = time.time() - 600
    os.utime(copilot / "session-state" / SID_EVENTS / "events.jsonl", (stamp, stamp))
    claude = build_claude_home(root / "claude")
    write_extra_claude_sessions(claude)
    custom = root / "my-claude"  # a folder to point the Settings test at
    (custom / "agents").mkdir(parents=True)
    (custom / "agents" / "auditor.md").write_text("---\ndescription: Audits\n---\n")
    (custom / "commands").mkdir()
    (custom / "commands" / "ship.md").write_text("Ship it\n")
    (custom / "skills" / "pdf").mkdir(parents=True)
    (custom / "skills" / "pdf" / "SKILL.md").write_text("---\nname: pdf\n---\n")
    jobs = root / "jobs"
    jobs.mkdir()
    (jobs / "work-items.json").write_text(json.dumps(JOB_CONFIG))
    (jobs / "work-items.prompt.md").write_text("Fetch items from {{site}}")
    app = create_app(
        {
            "copilot": CopilotProvider(copilot),
            "claude": ClaudeProvider(claude),
            "fake": ScriptedProvider(),
        },
        data_dir=root / "data",
        ask_rules_path=root / "ask-rules.json",
        job_config_dir=jobs,
        folder_picker=_stub_picker(root),
        index_interval=1.0,
    )
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main(int(sys.argv[1]))
