"""Find and summarise Claude Code transcripts under ``<home>/projects/<encoded-cwd>/<id>.jsonl``.

Listing must stay cheap, so a session's summary comes from the first and last 64 KB of its file
(the SDK's own ``list_sessions`` does the same). Why not call the SDK? It reads the global
``CLAUDE_CONFIG_DIR`` environment variable, which is awkward to point at a test folder and not
thread-safe. The fields used below are the ones the SDK documents.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CHUNK = 64 * 1024
SESSION_FILE_RE = re.compile(r"^([0-9a-fA-F-]{8,64})\.jsonl$")
_COMMANDISH = ("<command-name>", "<local-command", "<command-message>")


@dataclass(frozen=True, slots=True)
class TranscriptMeta:
    id: str
    path: Path
    cwd: str
    branch: str
    title: str
    created_at: str
    updated_at: str
    mtime_ns: int


def project_dirs(home: Path) -> list[Path]:
    try:
        return sorted(p for p in (home / "projects").iterdir() if p.is_dir())
    except OSError:
        return []


def transcript_files(home: Path) -> Iterator[tuple[str, Path]]:
    """Yield ``(session id, path)``. A session found twice (worktrees) is reported once."""
    seen: set[str] = set()
    for project in project_dirs(home):
        try:
            entries = sorted(project.iterdir())
        except OSError:
            continue
        for entry in entries:
            match = SESSION_FILE_RE.match(entry.name)
            if match and match.group(1) not in seen and entry.is_file():
                seen.add(match.group(1))
                yield match.group(1), entry


def find_transcript(home: Path, sid: str) -> Path | None:
    """Locate a transcript by id. ``sid`` is compared to file names, never joined into a path."""
    for found, path in transcript_files(home):
        if found == sid:
            return path
    return None


def _lines(text: str, *, drop_first: bool, drop_last: bool) -> list[dict[str, Any]]:
    raw = text.split("\n")
    if drop_first and raw:
        raw = raw[1:]  # the chunk started mid-line
    if drop_last and raw:
        raw = raw[:-1]  # the chunk ended mid-line
    out: list[dict[str, Any]] = []
    for line in raw:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _iso(value: object) -> str:
    if not isinstance(value, str):
        return ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text_of(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            b["text"]
            for b in content
            if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
        )
    return ""


def _is_tool_result(entry: dict[str, Any]) -> bool:
    content = (entry.get("message") or {}).get("content")
    return isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content
    )


def _first_prompt(head: list[dict[str, Any]]) -> str:
    for entry in head:
        if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isCompactSummary"):
            continue
        if _is_tool_result(entry):
            continue
        text = " ".join(_text_of(entry.get("message")).split())
        if text and not text.startswith(_COMMANDISH):
            return text[:200]
    return ""


def _last_field(entries: list[dict[str, Any]], key: str) -> str:
    for entry in reversed(entries):
        value = entry.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def read_meta(sid: str, path: Path) -> TranscriptMeta | None:
    """Summarise one transcript, or ``None`` for sidechains and files with nothing to show."""
    try:
        stat = path.stat()
        with path.open("rb") as fh:
            head_bytes = fh.read(CHUNK)
            fh.seek(max(0, stat.st_size - CHUNK))
            tail_bytes = fh.read()
    except OSError:
        return None
    head = _lines(
        head_bytes.decode("utf-8", errors="replace"),
        drop_first=False,
        drop_last=stat.st_size > CHUNK,
    )
    tail = _lines(
        tail_bytes.decode("utf-8", errors="replace"),
        drop_first=stat.st_size > CHUNK,
        drop_last=False,
    )
    if head and head[0].get("isSidechain"):
        return None
    title = (
        _last_field(tail, "customTitle")
        or _last_field(head, "customTitle")
        or _last_field(tail, "aiTitle")
        or _last_field(head, "aiTitle")
        or _first_prompt(head)
    )
    if not title:
        return None  # metadata-only file: nothing a person could recognise it by
    created = next((_iso(e.get("timestamp")) for e in head if e.get("timestamp")), "")
    updated = datetime.fromtimestamp(stat.st_mtime, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return TranscriptMeta(
        id=sid,
        path=path,
        cwd=next((e["cwd"] for e in head if isinstance(e.get("cwd"), str) and e["cwd"]), ""),
        branch=_last_field(tail, "gitBranch") or _last_field(head, "gitBranch"),
        title=title[:200],
        created_at=created or updated,
        updated_at=updated,
        mtime_ns=stat.st_mtime_ns,
    )


def append_title(path: Path, sid: str, title: str) -> None:
    """Name a session the way ``claude`` and the SDK's ``rename_session`` do: append a
    ``custom-title`` line; the last one wins when the list is built.

    We write it ourselves instead of calling ``rename_session`` because that function looks the
    file up under the process's own ``CLAUDE_CONFIG_DIR``, not under the folder this provider was
    given. Appending (never creating) means we cannot make a transcript that ``claude`` has not
    started: a pre-made file could make it refuse the session id.
    """
    line = json.dumps({"type": "custom-title", "customTitle": title, "sessionId": sid}) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)
