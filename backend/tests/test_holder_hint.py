"""A read-only session must say WHICH process holds it, so the person can find and exit it."""

from __future__ import annotations

import json
import os
from pathlib import Path

from app.procutil import _age, describe_holder
from app.providers.claude import ClaudeProvider
from app.providers.copilot import CopilotProvider
from tests.conftest import SID_C1, SID_EVENTS

FOREIGN_PID = 1


def test_age_wording() -> None:
    assert _age(5) == "under a minute"
    assert _age(30 * 60) == "30 min"
    assert _age(5 * 3600) == "5 h"
    assert _age(3 * 86400) == "3 d"


def test_describe_holder() -> None:
    mine = describe_holder(os.getpid())
    assert f"pid {os.getpid()}" in mine and "running" in mine
    assert describe_holder(2**22 + 999) == f"pid {2**22 + 999}"  # gone: still says which pid


def test_claude_names_the_holder(claude_home: Path) -> None:
    (claude_home / "sessions" / f"{FOREIGN_PID}.json").write_text(
        json.dumps(
            {"pid": FOREIGN_PID, "sessionId": SID_C1, "status": "idle", "version": "2.1.358"}
        )
    )
    status = ClaudeProvider(claude_home).status(SID_C1)
    assert status.owner == "cli" and f"pid {FOREIGN_PID}" in status.holder


def test_claude_unreadable_status_says_so(claude_home: Path) -> None:
    (claude_home / "sessions" / f"{FOREIGN_PID}.json").write_text("{ broken")
    status = ClaudeProvider(claude_home).status(SID_C1)
    assert status.owner == "cli" and "could not be read" in status.holder


def test_copilot_names_the_holder(copilot_home: Path) -> None:
    (copilot_home / "session-state" / SID_EVENTS / f"inuse.{FOREIGN_PID}.lock").write_text("")
    status = CopilotProvider(copilot_home).status(SID_EVENTS)
    assert status.owner == "cli" and f"pid {FOREIGN_PID}" in status.holder


def test_nobody_holding_means_no_hint(claude_home: Path) -> None:
    assert ClaudeProvider(claude_home).status(SID_C1).holder == ""
