"""Folder handling for new sessions: tidy a pasted path, check it, and suggest recent folders.

The native "choose a folder" dialog lives in ``app.native_picker``.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# A folder picker returns the chosen absolute path, or None if the user cancelled.
FolderPicker = Callable[[], Awaitable[str | None]]

_QUOTES = "\"'`"


@dataclass(frozen=True, slots=True)
class FolderCheck:
    ok: bool
    path: str  # the tidied absolute path ("" if it could not be made one)
    reason: str = ""  # why it is not usable, in words a person can act on


def tidy(raw: str) -> str:
    """Strip spaces and the quotes Finder and terminals add when a path is copied or dragged in."""
    text = raw.strip().strip(_QUOTES).strip()
    return text.replace("\\ ", " ")  # a dragged-in path escapes spaces as "\ "


def check_folder(raw: str) -> FolderCheck:
    """Expand ``~``, require an absolute path, and require an existing folder."""
    text = tidy(raw)
    if not text:
        return FolderCheck(False, "", "Enter a folder, or choose one in Finder.")
    expanded = Path(os.path.expanduser(text))
    if not expanded.is_absolute():
        return FolderCheck(False, "", "Use a full path (starting with / or ~), not a relative one.")
    path = os.path.normpath(expanded)
    if not os.path.exists(path):
        return FolderCheck(False, path, f"That folder does not exist: {path}")
    if not os.path.isdir(path):
        return FolderCheck(False, path, f"That is a file, not a folder: {path}")
    if not os.access(path, os.R_OK | os.X_OK):
        return FolderCheck(False, path, f"This app is not allowed to open that folder: {path}")
    return FolderCheck(True, path)


def recent_folders(rows: list[dict[str, Any]], exclude_under: Path, limit: int = 12) -> list[str]:
    """Distinct, still-existing session folders, most recently used first (job folders excluded)."""
    skip = os.path.normpath(exclude_under)
    seen: dict[str, str] = {}
    for row in sorted(rows, key=lambda r: r.get("updated_at") or "", reverse=True):
        cwd = row.get("cwd") or ""
        if not cwd or cwd in seen:
            continue
        norm = os.path.normpath(cwd)
        if norm == skip or norm.startswith(skip + os.sep) or not os.path.isdir(norm):
            continue
        seen[cwd] = norm
        if len(seen) >= limit:
            break
    return list(seen.values())
