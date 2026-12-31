"""A session the web app holds that no provider has written to disk yet.

Claude (and Copilot) only create their transcript once the first message is sent, and the list
is built from transcripts, so without this a session started from "+ New" with no first message
would be invisible. The core builds one stub per held session and merges it into the list and the
thread header; once the provider has its own record the stub is ignored.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_TITLE = "New session"


@dataclass(frozen=True, slots=True)
class HeldStub:
    provider: str
    id: str
    title: str
    cwd: str
    mode: str
    state: str  # starting | ready | failed
    working: bool
    created_at: str

    def meta(self) -> dict[str, Any]:
        """Shaped like an index row, so list and thread code treat it like any other session."""
        return {
            "provider": self.provider,
            "id": self.id,
            "title": self.title,
            "cwd": self.cwd,
            "repository": Path(self.cwd).name if self.cwd else "",
            "branch": "",
            "created_at": self.created_at,
            "updated_at": self.created_at,
        }


def held_meta(provider: str, sid: str, stubs: Sequence[HeldStub]) -> dict[str, Any] | None:
    """The stub's header fields for one session, or None if the app does not hold it."""
    for stub in stubs:
        if (stub.provider, stub.id) == (provider, sid):
            return {k: v for k, v in stub.meta().items() if k not in ("provider", "id")}
    return None
