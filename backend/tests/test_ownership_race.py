"""Regression: a runtime this app has JUST spawned must count as ours immediately.

Bug seen in real use: the "own pids" lookup is cached for a second. A take-over spawns a new
runtime; if the cache was filled just before, the new process looked foreign, so the web UI said
"opened in a terminal, read-only" about a session it had successfully taken over.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.procutil import is_own, own_pids
from app.providers.claude import ClaudeProvider
from app.providers.copilot import CopilotProvider
from tests.conftest import SID_C1, SID_EVENTS

FOREIGN_PID = 1  # alive, and never our child


@pytest.fixture
def child_after_cache_filled() -> Iterator[subprocess.Popen[bytes]]:
    own_pids()  # the cache is now filled and does NOT know the child below
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield proc
    proc.kill()
    proc.wait()


def test_a_process_spawned_after_the_cache_was_filled_is_ours(
    child_after_cache_filled: subprocess.Popen[bytes],
) -> None:
    assert child_after_cache_filled.pid not in own_pids()  # the stale cache really is stale
    assert is_own(child_after_cache_filled.pid) is True


def test_foreign_and_dead_pids_are_still_not_ours() -> None:
    assert is_own(FOREIGN_PID) is False
    assert is_own(2**22 + 12345) is False


def test_claude_session_taken_over_just_now_reports_web_not_cli(
    claude_home: Path, child_after_cache_filled: subprocess.Popen[bytes]
) -> None:
    (claude_home / "sessions" / f"{child_after_cache_filled.pid}.json").write_text(
        json.dumps(
            {
                "pid": child_after_cache_filled.pid,
                "sessionId": SID_C1,
                "status": "idle",
                "version": "2.1.358",
            }
        )
    )
    assert ClaudeProvider(claude_home).status(SID_C1).owner == "web"


def test_copilot_session_taken_over_just_now_reports_web_not_cli(
    copilot_home: Path, child_after_cache_filled: subprocess.Popen[bytes]
) -> None:
    folder = copilot_home / "session-state" / SID_EVENTS
    (folder / f"inuse.{child_after_cache_filled.pid}.lock").write_text("")
    assert CopilotProvider(copilot_home).status(SID_EVENTS).owner == "web"


def test_a_foreign_holder_is_still_read_only_after_the_fix(claude_home: Path) -> None:
    (claude_home / "sessions" / f"{FOREIGN_PID}.json").write_text(
        json.dumps(
            {"pid": FOREIGN_PID, "sessionId": SID_C1, "status": "idle", "version": "2.1.358"}
        )
    )
    assert ClaudeProvider(claude_home).status(SID_C1).owner == "cli"
