"""Milestone 3: the Claude Code read path (listing, thread, ownership)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.procutil import clear_own_pids_cache
from app.providers.base import SessionProvider
from app.providers.claude import ClaudeProvider
from app.providers.claude.live import MIN_VERSION, parse_version, read_ownership
from tests.conftest import SID_C1, SID_C2, SID_C_META, SID_C_SIDE

FOREIGN_PID = 1


def write_status(
    home: Path, pid: int, sid: str, status: str = "idle", version: str = "2.1.358"
) -> None:
    (home / "sessions" / f"{pid}.json").write_text(
        json.dumps(
            {
                "pid": pid,
                "sessionId": sid,
                "status": status,
                "version": version,
                "kind": "interactive",
            }
        )
    )


@pytest.fixture(autouse=True)
def fresh_pid_cache() -> None:
    clear_own_pids_cache()


@pytest.fixture
def child() -> Iterator[subprocess.Popen[bytes]]:
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield proc
    proc.kill()
    proc.wait()


# --- listing ---------------------------------------------------------------------------------
def test_satisfies_contract_and_has_no_v1_capabilities(claude_home: Path) -> None:
    provider: SessionProvider = ClaudeProvider(claude_home)
    assert isinstance(provider, SessionProvider)
    assert provider.id == "claude"
    assert (
        not any(vars(provider.capabilities).values())
        if hasattr(provider.capabilities, "__dict__")
        else True
    )
    assert provider.capabilities.steer is False and provider.capabilities.compact is False


def test_scan_lists_real_sessions_only(claude_home: Path) -> None:
    records = {r.id: r for r in ClaudeProvider(claude_home).scan({})}
    assert set(records) == {SID_C1, SID_C2}  # metadata-only and sidechain files are skipped
    first = records[SID_C1]
    assert first.provider == "claude"
    assert first.title == "Find the demo files please"  # the isMeta command line is skipped
    assert (first.cwd, first.branch, first.repository) == (
        "/work/claude-demo",
        "feature/x",
        "claude-demo",
    )
    assert first.created_at == "2025-03-04T05:06:07Z"
    assert records[SID_C2].title == "A tidy title"  # aiTitle beats the first prompt


def test_scan_is_incremental_and_ids_include_all_files(claude_home: Path) -> None:
    provider = ClaudeProvider(claude_home)
    known = {r.id: r.source_mtime for r in provider.scan({})}
    assert list(provider.scan(known)) == []
    assert {SID_C1, SID_C2, SID_C_META, SID_C_SIDE} <= provider.session_ids()


def test_large_transcript_summary_reads_only_head_and_tail(tmp_path: Path) -> None:
    from tests.conftest import cl, write_events

    home = tmp_path / "h"
    big = [cl("user", {"role": "user", "content": "the opening request"})]
    big += [
        cl(
            "assistant",
            {"id": f"m{i}", "role": "assistant", "content": [{"type": "text", "text": "z" * 500}]},
        )
        for i in range(400)
    ]
    big.append(cl("custom-title", customTitle="Final custom title"))
    write_events(home / "projects" / "-p" / f"{SID_C1}.jsonl", big)
    (record,) = ClaudeProvider(home).scan({})
    assert record.title == "Final custom title"


# --- thread ----------------------------------------------------------------------------------
def test_thread_structure(claude_home: Path) -> None:
    thread = ClaudeProvider(claude_home).thread(SID_C1)
    assert [t.user for t in thread.turns] == [
        "Find the demo files please"
    ]  # meta + sidechain dropped
    nodes = thread.turns[0].nodes
    # m1 streamed as three entries -> ONE node; m2 and m3 follow.
    assert len(nodes) == 3
    first = nodes[0]
    assert first.content == "Looking now."
    assert first.reasoning_hidden and first.reasoning == ""  # signature only: "not recorded"
    assert first.model == "claude-demo-1"
    bash = first.tool_calls[0]
    assert (bash.name, bash.purpose, bash.result) == ("Bash", "List the folder", "a.txt\nb.txt")
    assert nodes[2].content == "All done."
    assert thread.models == ["claude-demo-1"]


def test_subagent_is_nested_under_its_launching_tool(claude_home: Path) -> None:
    thread = ClaudeProvider(claude_home).thread(SID_C1)
    agent_call = thread.turns[0].nodes[1].tool_calls[0]
    assert agent_call.result == "sub done"  # result given as a list of text blocks
    assert [n.content for n in agent_call.nested] == ["found it in the subagent"]
    (sub,) = thread.subagents
    assert (sub.id, sub.name, sub.tool_call_id, sub.total_tool_calls) == (
        "abc123",
        "explorer",
        "tu2",
        0,
    )


def test_usage_counts_each_message_once_and_rolls_up_subagents(claude_home: Path) -> None:
    usage = ClaudeProvider(claude_home).thread(SID_C1).usage
    # Main session: m1 appears in three entries (max per field, counted once): 10 in / 9 out;
    # m2: 5/2; m3: 7/3 = 22 in / 14 out. The subagent adds its own 2 in / 2 out on top.
    assert (usage.input_tokens, usage.output_tokens) == (24, 16)
    assert usage.by_model["claude-demo-1"]["input_tokens"] == 24  # per-model totals roll up too
    assert (usage.cache_read_tokens, usage.cache_write_tokens) == (3, 2)
    assert usage.cost_nano_aiu == 0  # Claude reports tokens only


def test_missing_or_broken_transcripts_do_not_raise(claude_home: Path) -> None:
    provider = ClaudeProvider(claude_home)
    assert provider.thread("55555555-5555-4555-8555-555555555555").turns == []
    path = next((claude_home / "projects").rglob(f"{SID_C2}.jsonl"))
    path.write_text("garbage\n{not json\n")
    assert provider.thread(SID_C2).turns == []
    with pytest.raises(ValueError):
        provider.thread("../../etc")


# --- ownership -------------------------------------------------------------------------------
def test_parse_version() -> None:
    assert parse_version("2.1.358") == (2, 1, 358)
    assert parse_version("2.1.358 (Claude Code)") == (2, 1, 358)
    assert parse_version("garbage") is None and parse_version(None) is None
    assert MIN_VERSION == (2, 1, 269)


def test_no_status_folder_means_nobody_holds_it(claude_home: Path) -> None:
    (claude_home / "sessions").rmdir()
    assert ClaudeProvider(claude_home).status(SID_C1).owner is None


def test_dead_pid_status_file_is_ignored(claude_home: Path) -> None:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    write_status(claude_home, proc.pid, SID_C1)
    assert ClaudeProvider(claude_home).status(SID_C1).owner is None


def test_foreign_holder_makes_session_cli_only_for_that_session(claude_home: Path) -> None:
    write_status(claude_home, FOREIGN_PID, SID_C1)
    provider = ClaudeProvider(claude_home)
    assert provider.status(SID_C1).owner == "cli"
    assert provider.status(SID_C1).live
    assert provider.status(SID_C2).owner is None


def test_own_descendant_is_web(claude_home: Path, child: subprocess.Popen[bytes]) -> None:
    write_status(claude_home, child.pid, SID_C1)
    assert ClaudeProvider(claude_home).status(SID_C1).owner == "web"


def test_idle_over_two_hours_is_not_live_but_still_cli(claude_home: Path) -> None:
    write_status(claude_home, FOREIGN_PID, SID_C1)
    path = next((claude_home / "projects").rglob(f"{SID_C1}.jsonl"))
    old = time.time() - 3 * 3600
    os.utime(path, (old, old))
    status = ClaudeProvider(claude_home).status(SID_C1)
    assert status.owner == "cli" and not status.live and not status.working


def test_busy_holder_means_working(claude_home: Path) -> None:
    write_status(claude_home, FOREIGN_PID, SID_C1, status="busy")
    path = next((claude_home / "projects").rglob(f"{SID_C1}.jsonl"))
    old = time.time() - 600
    os.utime(path, (old, old))
    assert ClaudeProvider(claude_home).status(SID_C1).working is True


def test_unreadable_status_file_of_a_living_process_fails_closed(claude_home: Path) -> None:
    (claude_home / "sessions" / f"{FOREIGN_PID}.json").write_text("{ broken")
    provider = ClaudeProvider(claude_home)
    assert provider.status(SID_C1).owner == "cli"  # cannot rule anything out
    assert provider.status(SID_C2).owner == "cli"
    assert read_ownership(claude_home).readable is False


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions")
def test_unreadable_status_folder_fails_closed(claude_home: Path) -> None:
    folder = claude_home / "sessions"
    folder.chmod(0o000)
    try:
        assert ClaudeProvider(claude_home).status(SID_C1).owner == "cli"
    finally:
        folder.chmod(0o700)


def test_old_claude_version_is_flagged_unsupported(claude_home: Path) -> None:
    write_status(claude_home, FOREIGN_PID, SID_C1, version="2.0.1")
    assert read_ownership(claude_home).supported is False
    write_status(claude_home, FOREIGN_PID, SID_C1, version="2.1.358")
    assert read_ownership(claude_home).supported is True


def test_bad_session_id_fails_closed(claude_home: Path) -> None:
    assert ClaudeProvider(claude_home).status("../x").owner == "cli"


def test_version_token(claude_home: Path) -> None:
    provider = ClaudeProvider(claude_home)
    assert provider.version(SID_C1).endswith("-I")
    assert provider.version("55555555-5555-4555-8555-555555555555") == "0-I"


def test_tool_outcome_and_reply_time_are_recorded(claude_home: Path) -> None:
    first = ClaudeProvider(claude_home).thread(SID_C1).turns[0].nodes[0]
    assert first.timestamp == "2025-03-04T05:06:07.000Z"
    assert first.tool_calls[0].success is True  # a result came back and it was not an error


def test_a_tool_result_marked_as_an_error_is_a_failure(tmp_path: Path) -> None:
    from tests.conftest import assistant, cl, write_events

    use = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "false"}}
    err = {"type": "tool_result", "tool_use_id": "t1", "content": "boom", "is_error": True}
    pending = {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "sleep 9"}}
    write_events(
        tmp_path / "projects" / "-p" / f"{SID_C1}.jsonl",
        [
            cl("user", {"role": "user", "content": "go"}),
            assistant("a", use),
            cl("user", {"role": "user", "content": [err]}),
            assistant("b", pending),
        ],
    )
    nodes = ClaudeProvider(tmp_path).thread(SID_C1).turns[0].nodes
    assert nodes[0].tool_calls[0].success is False
    assert nodes[1].tool_calls[0].success is None  # still running: no result yet
