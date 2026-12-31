"""The contract every provider adapter implements.

C# note: ``typing.Protocol`` is *structural* typing. A class satisfies it by having the right
members; it never writes ``: ISessionProvider``. ``mypy`` is the compiler that checks this, and
``@runtime_checkable`` additionally lets ``isinstance(x, SessionProvider)`` check member names
at runtime (names only, not signatures).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol, runtime_checkable

from app.models import (
    Capabilities,
    Catalog,
    Decision,
    JobRun,
    NewSession,
    PermissionAsk,
    SendOptions,
    SessionRecord,
    Status,
    Thread,
)


@runtime_checkable
class PermissionGate(Protocol):
    """What the core gives a provider so it can show a human a permission card.

    C# note: this is the dependency the provider receives (constructor/method injection). The
    provider never decides whether to ask: it reports every request and obeys the answer.
    """

    def is_protected(self, kind: str, argument: str) -> bool:
        """True if the ask list says a human must always see this (Allow all cannot skip it)."""
        ...

    async def ask(self, ask: PermissionAsk) -> Decision: ...

    def emit(self, event: dict[str, Any]) -> None:
        """Push an ``event`` (with an optional ``working`` flag) to the web stream."""
        ...


@runtime_checkable
class ControlledSession(Protocol):
    id: str

    async def send(self, prompt: str, options: SendOptions) -> None: ...

    async def abort(self) -> None: ...

    async def set_mode(self, mode: str) -> None: ...

    async def release(self) -> str:
        """Hand the session back. Returns the command that resumes it in a terminal."""
        ...


@runtime_checkable
class SessionProvider(Protocol):
    id: str  # "copilot" | "claude"
    capabilities: Capabilities

    def scan(self, known: dict[str, int]) -> Iterable[SessionRecord]:
        """Yield sessions that are new or whose ``source_mtime`` differs from ``known[id]``."""
        ...

    def session_ids(self) -> set[str]:
        """Every session id the provider currently has, so the indexer can drop deleted ones."""
        ...

    def thread(self, sid: str) -> Thread: ...

    def status(self, sid: str) -> Status:
        """Must fail closed: if ownership cannot be read, report ``owner="cli"``."""
        ...

    def version(self, sid: str) -> str:
        """Cheap change token the UI polls to decide whether to reload a thread."""
        ...

    async def catalog(self, cwd: str) -> Catalog: ...

    async def create(self, spec: NewSession, gate: PermissionGate) -> ControlledSession: ...

    async def take_over(self, sid: str, gate: PermissionGate) -> ControlledSession: ...

    async def run_once(self, job: JobRun) -> str: ...
