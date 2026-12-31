"""Session stats (subagents rolled up) and the change report (files, shell, external writes)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.changes import is_external_write, split_mcp_name, summarize_changes
from app.control import Held
from app.events import EventBus
from app.gate import SessionGate
from app.models import Node, Subagent, Thread, ToolCall, Turn, Usage
from app.perms import AskPolicy
from app.providers.claude import ClaudeProvider
from app.stats import compute_stats
from tests.conftest import SID_C1


def call(
    name: str,
    args: dict[str, Any] | None = None,
    result: str | None = "ok",
    nested: list[Node] | None = None,
) -> ToolCall:
    return ToolCall(
        id=f"id-{name}-{len(args or {})}",
        name=name,
        arguments=args or {},
        result=result,
        nested=nested or [],
    )


def node(*calls: ToolCall, model: str = "m1") -> Node:
    return Node(content="x", model=model, tool_calls=list(calls))


def turns(*nodes: Node) -> list[Turn]:
    return [Turn(user="q", nodes=list(nodes))]


# --- stats ----------------------------------
def test_stats_count_everything_including_subagent_work() -> None:
    sub = node(call("Read"), call("Grep"), model="small")
    main = node(call("Bash"), call("Agent", nested=[sub]), call("Bash"))
    usage = Usage(
        input_tokens=30,
        output_tokens=12,
        cache_read_tokens=5,
        cost_nano_aiu=2_000_000_000,
        by_model={"m1": {"input_tokens": 30}},
    )
    thread = Thread(
        turns=turns(main, node(call("Edit"))),
        models=["m1"],
        usage=usage,
        subagents=[Subagent(id="a")],
    )
    s = compute_stats(thread, "2025-01-01T00:00:00Z", "2025-01-01T01:30:00Z")
    assert (s["turns"], s["messages"], s["subagents"]) == (1, 3, 1)
    assert s["tool_calls"] == 6  # Bash, Agent, Bash, Read, Grep, Edit
    assert s["tools"]["Bash"] == 2 and list(s["tools"])[0] == "Bash"  # most used first
    assert (s["subagent_messages"], s["subagent_tool_calls"]) == (1, 2)
    assert s["models"] == ["m1", "small"]  # a subagent's model counts
    assert s["model_calls"] == {"m1": 2, "small": 1}  # replies per model, subagents included
    assert (s["input_tokens"], s["output_tokens"], s["cache_read_tokens"]) == (30, 12, 5)
    assert s["cost_nano_aiu"] == 2_000_000_000 and s["by_model"]["m1"]["input_tokens"] == 30
    assert s["duration_seconds"] == 5400


def test_stats_tolerate_missing_times_and_empty_threads() -> None:
    s = compute_stats(Thread())
    assert s["turns"] == 0 and s["tool_calls"] == 0 and s["duration_seconds"] is None
    assert compute_stats(Thread(), "garbage", "2025-01-01T00:00:00Z")["duration_seconds"] is None


def test_real_claude_fixture_rolls_up_its_subagent(claude_home: Path) -> None:
    thread = ClaudeProvider(claude_home).thread(SID_C1)
    s = compute_stats(thread)
    assert s["subagents"] == 1 and s["subagent_messages"] == 1
    assert (s["input_tokens"], s["output_tokens"]) == (24, 16)  # main 22/14 + subagent 2/2
    assert s["tool_calls"] == 2 and s["tools"] == {"Bash": 1, "Agent": 1}


# --- files ----------------------------------
def test_file_writes_are_collected_with_created_versus_modified() -> None:
    changes = summarize_changes(turns(node(
        call("Write", {"file_path": "/p/new.py"}, "File created successfully at: /p/new.py"),
        call("Write", {"file_path": "/p/old.py"}, "The file /p/old.py has been updated."),
        call("Edit", {"file_path": "/p/old.py"}, "ok"),
        call("Edit", {"file_path": "/p/old.py"}, "ok"),
        call("create_file", {"path": "/p/other.txt"}, None),
        call("Read", {"file_path": "/p/ignored.py"}),
    )))  # fmt: skip
    by_path = {f["path"]: f for f in changes["files"]}
    assert set(by_path) == {"/p/new.py", "/p/old.py", "/p/other.txt"}  # a Read is not a change
    assert by_path["/p/new.py"]["action"] == "created"
    assert (by_path["/p/old.py"]["action"], by_path["/p/old.py"]["count"]) == ("modified", 3)
    assert by_path["/p/old.py"]["tools"] == ["Write", "Edit"]
    assert by_path["/p/other.txt"]["action"] == "created"


def test_a_file_created_then_edited_stays_created() -> None:
    changes = summarize_changes(turns(node(
        call("Write", {"file_path": "/p/a"}, "File created successfully"),
        call("Edit", {"file_path": "/p/a"}, "ok"),
    )))  # fmt: skip
    assert changes["files"][0]["action"] == "created"


def test_file_writes_inside_subagents_count() -> None:
    inner = node(call("Write", {"file_path": "/p/from_sub.py"}, "File created"))
    changes = summarize_changes(turns(node(call("Agent", nested=[inner]))))
    assert [f["path"] for f in changes["files"]] == ["/p/from_sub.py"]


def test_write_tools_without_a_path_are_skipped_not_crashed() -> None:
    assert (
        summarize_changes(turns(node(call("Write", {}), call("Edit", {"file_path": 5}))))["files"]
        == []
    )


# --- shell ----------------------------------
@pytest.mark.parametrize(
    ("command", "kind", "external"),
    [
        ("echo hi > out.txt", "file", False),
        ("cat a >> log.txt", "file", False),
        ("touch x && mkdir y", "file", False),
        ("sed -i '' 's/a/b/' f", "file", False),
        ("git commit -m x", "git", False),
        ("npm install left-pad", "packages", False),
        ("git push origin main", "git push", True),
        ("git -C ../x push", "git push", True),
        ("curl -X POST https://api.example.com/x -d '{}'", "HTTP write", True),
        ("gh pr create --fill", "GitHub", True),
        ("kubectl apply -f x.yaml", "cloud/cluster", True),
    ],
)
def test_shell_writes_are_classified(command: str, kind: str, external: bool) -> None:
    (found,) = summarize_changes(turns(node(call("Bash", {"command": command}))))["shell_writes"]
    assert (found["kind"], found["external"]) == (kind, external)


@pytest.mark.parametrize(
    "command",
    [
        "ls -la",
        "git status",
        "git log --oneline",
        "cat a.txt",
        "grep x f > /dev/null",
        "echo hi 2>&1",
        "curl https://example.com",
    ],
)
def test_read_only_shell_commands_are_not_reported(command: str) -> None:
    assert summarize_changes(turns(node(call("Bash", {"command": command}))))["shell_writes"] == []


# --- external (MCP) writes ----------------------------------
def test_mcp_names() -> None:
    assert split_mcp_name("mcp__tracker__createIssue") == ("tracker", "createIssue")
    assert split_mcp_name("Bash") is None and split_mcp_name("mcp__x") is None


@pytest.mark.parametrize(
    ("tool", "write"),
    [
        ("createJiraIssue", True), ("jira_add_comment", True), ("transition-issue", True),
        ("update_page", True),
        ("getJiraIssue", False), ("searchIssues", False), ("list_projects", False),
        ("fetch", False),
        ("get_or_create_thing", False),  # the first word decides: it starts as a read
    ],
)  # fmt: skip
def test_read_versus_write_verbs(tool: str, write: bool) -> None:
    assert is_external_write(tool) is write


def test_external_writes_are_listed_with_a_summary_and_reads_only_counted() -> None:
    changes = summarize_changes(turns(node(
        call("mcp__tracker__createIssue", {"summary": "Fix login"}, "KEY-1 created"),
        call("mcp__tracker__addComment", {"issueKey": "KEY-1", "body": "Done"}, None),
        call("mcp__tracker__getIssue", {"key": "KEY-1"}),
        call("mcp__tracker__searchIssues", {"query": "x"}),
    )))  # fmt: skip
    assert [(e["server"], e["tool"]) for e in changes["external"]] == [
        ("tracker", "createIssue"),
        ("tracker", "addComment"),
    ]
    assert (
        changes["external"][0]["summary"] == "summary: Fix login"
        and changes["external"][0]["has_result"] is True
    )
    assert changes["external"][1]["has_result"] is False  # asked, but no result recorded
    assert changes["external_reads"] == 2


def test_empty_session_reports_nothing() -> None:
    assert summarize_changes([]) == {
        "files": [],
        "shell_writes": [],
        "external": [],
        "external_reads": 0,
    }


# --- the API carries all of it ----------------------------------------------
def test_session_detail_includes_stats_and_changes_and_list_carries_the_mode(
    tmp_path: Path, claude_home: Path
) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(
        {"claude": ClaudeProvider(claude_home)},
        frontend_dist=tmp_path / "none",
        data_dir=tmp_path / "data",
        run_indexer=False,
        ask_rules_path=tmp_path / "ask.json",
    )
    app.state.indexer.run_once()
    client = TestClient(app, base_url="http://127.0.0.1")
    body = client.get(f"/api/sessions/claude/{SID_C1}").json()
    assert body["stats"]["subagents"] == 1 and body["stats"]["input_tokens"] == 24
    assert body["stats"]["duration_seconds"] is not None
    assert set(body["changes"]) == {"files", "shell_writes", "external", "external_reads"}
    items = client.get("/api/sessions").json()["items"]
    assert all("perm_mode" in i and i["perm_mode"] == "" for i in items)  # not web-controlled
    held_gate = SessionGate(AskPolicy.defaults(), EventBus())
    held_gate.mode = "allow-all"
    app.state.manager.held[("claude", SID_C1)] = Held("claude", SID_C1, held_gate)
    assert any(i["perm_mode"] == "allow-all" for i in client.get("/api/sessions").json()["items"])
