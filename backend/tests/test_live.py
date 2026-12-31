"""Ownership and live status. Foreign holder = a real, living process that is not our child."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.procutil import clear_own_pids_cache, pid_alive
from app.providers.copilot.live import session_status, tool_calls_in_flight
from tests.conftest import ev, write_events

FOREIGN_PID = 1  # init/launchd: alive, and never a descendant of the test process


@pytest.fixture(autouse=True)
def fresh_pid_cache() -> None:
    clear_own_pids_cache()  # the test spawns children; a stale cache would not know them


@pytest.fixture
def sdir(tmp_path: Path) -> Path:
    d = tmp_path / "session-state" / "aaaaaaaa-1111-4000-8000-000000000009"
    d.mkdir(parents=True)
    write_events(d / "events.jsonl", [ev("user.message", {"content": "hi"})])
    return d


def lock(d: Path, pid: int) -> None:
    (d / f"inuse.{pid}.lock").write_text("")


def age(d: Path, seconds: float) -> None:
    t = time.time() - seconds
    os.utime(d / "events.jsonl", (t, t))


@pytest.fixture
def child() -> Iterator[subprocess.Popen[bytes]]:
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield proc
    proc.kill()
    proc.wait()


def dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_no_lock_means_nobody_holds_it(sdir: Path) -> None:
    status = session_status(sdir)
    assert (status.owner, status.live, status.working) == (None, False, False)


def test_dead_pid_lock_is_stale(sdir: Path) -> None:
    lock(sdir, dead_pid())
    assert session_status(sdir).owner is None


def test_foreign_living_pid_is_cli(sdir: Path) -> None:
    assert pid_alive(FOREIGN_PID)
    lock(sdir, FOREIGN_PID)
    status = session_status(sdir)
    assert status.owner == "cli" and status.live


def test_own_descendant_is_web(sdir: Path, child: subprocess.Popen[bytes]) -> None:
    lock(sdir, child.pid)
    assert session_status(sdir).owner == "web"


def test_foreign_holder_wins_over_own(sdir: Path, child: subprocess.Popen[bytes]) -> None:
    lock(sdir, child.pid)
    lock(sdir, FOREIGN_PID)
    assert session_status(sdir).owner == "cli"


def test_idle_over_two_hours_is_not_live_but_still_cli(sdir: Path) -> None:
    lock(sdir, FOREIGN_PID)
    age(sdir, 3 * 3600)
    status = session_status(sdir)
    assert status.owner == "cli"  # read-only however old
    assert status.live is False and status.working is False


def test_working_when_events_are_fresh(sdir: Path) -> None:
    lock(sdir, FOREIGN_PID)
    assert session_status(sdir).working is True


def test_working_when_tool_call_in_flight(sdir: Path) -> None:
    lock(sdir, FOREIGN_PID)
    write_events(sdir / "events.jsonl", [ev("tool.execution_start", {"toolCallId": "t"})])
    age(sdir, 600)
    assert tool_calls_in_flight(sdir / "events.jsonl")
    assert session_status(sdir).working is True
    write_events(
        sdir / "events.jsonl",
        [
            ev("tool.execution_start", {"toolCallId": "t"}),
            ev("tool.execution_complete", {"toolCallId": "t"}),
        ],
    )
    age(sdir, 600)
    status = session_status(sdir)
    assert status.live and not status.working


def test_unparseable_lock_name_fails_closed(sdir: Path) -> None:
    (sdir / "inuse.garbage.lock").write_text("")
    assert session_status(sdir).owner == "cli"


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions")
def test_unreadable_folder_fails_closed(sdir: Path) -> None:
    sdir.chmod(0o000)
    try:
        assert session_status(sdir).owner == "cli"
    finally:
        sdir.chmod(0o700)


def test_hold_file_beside_the_lock_is_not_an_unknown_lock(
    sdir: Path, child: subprocess.Popen[bytes]
) -> None:
    """Regression: the runtime writes inuse.<pid>.lock AND inuse.<pid>.hold for its own session.
    The .hold file was read as an unknown lock, so the app released its own session."""
    lock(sdir, child.pid)
    (sdir / f"inuse.{child.pid}.hold").write_text("")
    status = session_status(sdir)
    assert status.owner == "web" and status.holder == ""


def test_a_foreign_hold_file_is_still_a_terminal(sdir: Path) -> None:
    (sdir / f"inuse.{FOREIGN_PID}.hold").write_text("")
    assert session_status(sdir).owner == "cli"


def test_an_unrecognised_inuse_file_still_fails_closed(sdir: Path) -> None:
    (sdir / "inuse.123.mystery").write_text("")
    assert session_status(sdir).owner == "cli"
