"""The change token the UI polls (``/version``) to decide whether to reload a thread."""

from __future__ import annotations

from pathlib import Path

from app.models import Status


def activity_flag(status: Status) -> str:
    """``A`` working, ``L`` live, ``I`` idle."""
    return "A" if status.working else "L" if status.live else "I"


def version_token(status: Status, source: Path | None, also_changed_ns: int = 0) -> str:
    """``<mtime_ns>-<size>-<flag>``, or ``0-<flag>`` when the session has no source file.

    ``also_changed_ns`` is the newest mtime of the session's other files (a subagent's
    transcript), so a subagent that is busy while the main file is quiet still changes the token.
    """
    flag = activity_flag(status)
    if source is None or not source.is_file():
        return f"0-{flag}"
    st = source.stat()
    return f"{max(st.st_mtime_ns, also_changed_ns)}-{st.st_size}-{flag}"
