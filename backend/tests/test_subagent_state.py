"""Is a subagent still running? Background agents get an instant "launched" result, so the call
alone proves nothing: the ended-notification and the agent's own file say what is going on."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

from app.providers.claude import ClaudeProvider
from app.providers.claude.thread import finished_agents, latest_subagent_mtime_ns
from tests.conftest import assistant, cl, write_events

SID = "99999999-9999-4999-8999-999999999999"
LAUNCHED = "Async agent launched successfully. The agent is working in the background."


def agent_call(tool_id: str, description: str = "Look around") -> dict[str, Any]:
    block = {
        "type": "tool_use",
        "id": tool_id,
        "name": "Agent",
        "input": {"description": description},
    }
    return assistant(f"m-{tool_id}", block)


def result(tool_id: str, text: str) -> dict[str, Any]:
    return cl(
        "user",
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": tool_id, "content": text}],
        },
    )


def notification(agent_id: str, status: str) -> dict[str, Any]:
    text = (
        f"<task-notification>\n<task-id>{agent_id}</task-id>\n<tool-use-id>x</tool-use-id>\n"
        f"<status>{status}</status>\n<summary>done</summary>\n</task-notification>"
    )
    return cl("user", {"role": "user", "content": text})


def build(
    tmp: Path, main: list[dict[str, Any]], agents: dict[str, str]
) -> tuple[ClaudeProvider, Path]:
    """A session; ``agents`` maps each subagent id to the id of the tool call that launched it."""
    folder = tmp / "projects" / "-p"
    write_events(folder / f"{SID}.jsonl", [cl("user", {"role": "user", "content": "go"}), *main])
    for agent_id, tool_id in agents.items():
        sub = folder / SID / "subagents"
        write_events(
            sub / f"agent-{agent_id}.jsonl",
            [
                cl("user", {"role": "user", "content": "task"}),
                assistant(f"s-{agent_id}", {"type": "text", "text": "working"}),
            ],
        )
        (sub / f"agent-{agent_id}.meta.json").write_text(json.dumps({"toolUseId": tool_id}))
    return ClaudeProvider(tmp), folder / f"{SID}.jsonl"


def state(provider: ClaudeProvider, agent_id: str):  # type: ignore[no-untyped-def]
    return next(s for s in provider.thread(SID).subagents if s.id == agent_id)


def test_a_background_agent_with_only_a_launch_result_is_not_done(tmp_path: Path) -> None:
    provider, _ = build(tmp_path, [agent_call("t-a1"), result("t-a1", LAUNCHED)], {"a1": "t-a1"})
    sub = state(provider, "a1")
    assert sub.done is False
    assert sub.last_activity.endswith("Z")  # the agent's own file says when it last did anything


@pytest.mark.parametrize("status", ["completed", "failed", "killed", "stopped"])
def test_an_ended_notification_marks_it_done(tmp_path: Path, status: str) -> None:
    provider, _ = build(
        tmp_path,
        [agent_call("t-a1"), result("t-a1", LAUNCHED), notification("a1", status)],
        {"a1": "t-a1"},
    )
    assert state(provider, "a1").done is True


def test_a_notification_for_another_agent_does_not_finish_this_one(tmp_path: Path) -> None:
    main = [
        agent_call("t-a1"),
        result("t-a1", LAUNCHED),
        agent_call("t-a2"),
        result("t-a2", LAUNCHED),
        notification("a2", "completed"),
    ]
    provider, _ = build(tmp_path, main, {"a1": "t-a1", "a2": "t-a2"})
    assert (state(provider, "a1").done, state(provider, "a2").done) == (False, True)


def test_a_non_ending_status_is_not_done(tmp_path: Path) -> None:
    provider, _ = build(
        tmp_path,
        [agent_call("t-a1"), result("t-a1", LAUNCHED), notification("a1", "running")],
        {"a1": "t-a1"},
    )
    assert state(provider, "a1").done is False


def test_a_foreground_agent_with_a_real_result_is_done(tmp_path: Path) -> None:
    provider, _ = build(
        tmp_path, [agent_call("t-a1"), result("t-a1", "Found three files.")], {"a1": "t-a1"}
    )
    assert state(provider, "a1").done is True


def test_an_agent_call_with_no_result_yet_is_not_done(tmp_path: Path) -> None:
    provider, _ = build(tmp_path, [agent_call("t-a1")], {"a1": "t-a1"})
    assert state(provider, "a1").done is False


def test_finished_agents_reads_only_real_notifications(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    path.write_text("no notification here\n")
    assert finished_agents(path) == set()
    assert finished_agents(tmp_path / "missing.jsonl") == set()
    write_events(path, [notification("abc-1", "completed"), notification("abc-2", "running")])
    assert finished_agents(path) == {"abc-1"}


def test_the_change_token_moves_when_only_a_subagent_file_changes(tmp_path: Path) -> None:
    provider, main = build(tmp_path, [agent_call("t-a1"), result("t-a1", LAUNCHED)], {"a1": "t-a1"})
    old = time.time() - 600
    os.utime(main, (old, old))
    for f in (tmp_path / "projects" / "-p" / SID / "subagents").glob("*"):
        os.utime(f, (old, old))
    before = provider.version(SID)
    agent_file = tmp_path / "projects" / "-p" / SID / "subagents" / "agent-a1.jsonl"
    with agent_file.open("a") as fh:
        fh.write("\n")  # the subagent did something; the main transcript is untouched
    assert provider.version(SID) != before
    assert latest_subagent_mtime_ns(main) > 0
    assert latest_subagent_mtime_ns(tmp_path / "nowhere" / "x.jsonl") == 0
