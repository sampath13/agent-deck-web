"""Live status and ownership from ``session-state/<id>/inuse.<pid>.lock`` files.

Two separate questions (spec 4.3):
* ownership: is a *living* process other than this app's own runtimes holding the session?
  If so it is ``cli`` (read-only in the web) however old the events file is.
* live / working: activity, judged from the events file's age and in-flight tool calls.

Everything that cannot be read fails closed: the session is reported as held by ``cli``.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from app.models import Owner, Status
from app.procutil import LIVE_MAX_AGE_S, WORKING_MAX_AGE_S, describe_holder, is_own, pid_alive

TAIL_BYTES = 512 * 1024
# Newer runtimes write inuse.<pid>.lock AND a zero-byte inuse.<pid>.hold for each live session; both
# name the same holder. Any other "inuse." file is still unreadable, so it fails closed.
_LOCK_RE = re.compile(r"^inuse\.(\d+)\.(?:lock|hold)$")


def tool_calls_in_flight(events_file: Path) -> bool:
    """True if a ``tool.execution_start`` in the last 512 KB has no matching complete."""
    try:
        with events_file.open("rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            fh.seek(max(0, size - TAIL_BYTES))
            tail = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return False
    started: set[str] = set()
    for line in tail.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue  # partial first line of the tail, or a torn write
        if not isinstance(event, dict):
            continue
        data = event.get("data")
        call_id = data.get("toolCallId") if isinstance(data, dict) else None
        if not isinstance(call_id, str):
            continue
        if event.get("type") == "tool.execution_start":
            started.add(call_id)
        elif event.get("type") == "tool.execution_complete":
            started.discard(call_id)
    return bool(started)


def session_status(session_dir: Path, *, now: float | None = None) -> Status:
    """Compute live/working/owner for one session folder. Never raises."""
    try:
        return _session_status(session_dir, now if now is not None else time.time())
    except Exception:  # noqa: BLE001 - fail closed on anything unexpected
        return Status(live=False, working=False, owner="cli")


def _session_status(session_dir: Path, now: float) -> Status:
    if not session_dir.exists():
        return Status()
    holders: list[int] = []
    unreadable = False
    for entry in session_dir.iterdir():
        if not entry.name.startswith("inuse."):
            continue
        match = _LOCK_RE.match(entry.name)
        if match is None:
            unreadable = True  # a lock file we do not understand: assume someone holds it
            continue
        pid = int(match.group(1))
        if pid_alive(pid):
            holders.append(pid)
    foreign = [p for p in holders if not is_own(p)]
    holder = ""
    if unreadable or foreign:
        holder = describe_holder(foreign[0]) if foreign else "a lock file that could not be read"
        owner: Owner = "cli"
    elif holders:
        owner = "web"
    else:
        owner = None
    events = session_dir / "events.jsonl"
    age = now - events.stat().st_mtime if events.is_file() else float("inf")
    held = bool(holders) or unreadable
    live = held and age < LIVE_MAX_AGE_S
    working = live and (age < WORKING_MAX_AGE_S or tool_calls_in_flight(events))
    return Status(live=live, working=working, owner=owner, holder=holder)
