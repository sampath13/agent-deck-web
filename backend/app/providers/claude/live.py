"""Live status and ownership from ``<home>/sessions/<pid>.json`` (Claude Code's status files).

The format is undocumented and may change, so ALL parsing of it stays in this module. Keys used
(seen in Claude Code 2.1.x): ``pid``, ``sessionId``, ``status`` (``idle`` / ``busy`` ...),
``version``, ``kind``. Anything not understood fails closed (see ``ClaudeOwnership``).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

from app.models import Owner, Status
from app.procutil import LIVE_MAX_AGE_S, WORKING_MAX_AGE_S, describe_holder, is_own, pid_alive

MIN_VERSION = (2, 1, 269)  # first Claude Code version whose status files this code relies on
_STATUS_FILE_RE = re.compile(r"^(\d+)\.json$")


def parse_version(text: object) -> tuple[int, ...] | None:
    if not isinstance(text, str):
        return None
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)", text)
    return tuple(int(g) for g in match.groups()) if match else None


@dataclass(frozen=True, slots=True)
class Holder:
    pid: int
    session_id: str
    status: str
    version: tuple[int, ...] | None


@dataclass(frozen=True, slots=True)
class ClaudeOwnership:
    holders: list[Holder]
    readable: bool  # False: we could not tell who holds sessions, so every session is "cli"

    @property
    def supported(self) -> bool:
        """True if every living holder is new enough to trust (take-over needs this)."""
        return self.readable and all(
            h.version is not None and h.version >= MIN_VERSION for h in self.holders
        )


def read_ownership(home: Path) -> ClaudeOwnership:
    sessions = home / "sessions"
    if not sessions.exists():
        return ClaudeOwnership([], True)  # Claude Code has never run here
    try:
        names = [p for p in sessions.iterdir() if _STATUS_FILE_RE.match(p.name)]
    except OSError:
        return ClaudeOwnership([], False)
    holders: list[Holder] = []
    readable = True
    for path in names:
        pid = int(path.name[:-5])
        if not pid_alive(pid):
            continue  # a leftover file from a process that has exited
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            session_id = data["sessionId"]
            if not isinstance(session_id, str):
                raise ValueError("sessionId")
        except (OSError, ValueError, KeyError, TypeError):
            readable = False  # a living process whose file we cannot understand
            continue
        holders.append(
            Holder(pid, session_id, str(data.get("status", "")), parse_version(data.get("version")))
        )
    return ClaudeOwnership(holders, readable)


def session_status(
    home: Path, sid: str, transcript: Path | None, *, now: float | None = None
) -> Status:
    """Never raises: anything unexpected is reported as held by ``cli``."""
    try:
        return _status(home, sid, transcript, now if now is not None else time.time())
    except Exception:  # noqa: BLE001 - fail closed
        return Status(owner="cli")


def _status(home: Path, sid: str, transcript: Path | None, now: float) -> Status:
    ownership = read_ownership(home)
    mine = [h for h in ownership.holders if h.session_id == sid]
    owner: Owner
    foreign = [h for h in mine if not is_own(h.pid)]
    holder = ""
    if not ownership.readable or foreign:
        owner = "cli"
        holder = (
            describe_holder(foreign[0].pid) if foreign else "status data that could not be read"
        )
    elif mine:
        owner = "web"
    else:
        owner = None
    try:
        age = now - transcript.stat().st_mtime if transcript is not None else float("inf")
    except OSError:
        age = float("inf")
    held = bool(mine)
    live = held and age < LIVE_MAX_AGE_S
    working = live and (any(h.status == "busy" for h in mine) or age < WORKING_MAX_AGE_S)
    return Status(live=live, working=working, owner=owner, holder=holder)
