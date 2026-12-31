"""A fake provider for testing the core's control logic without any real CLI."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.models import (
    Capabilities,
    Catalog,
    JobRun,
    NewSession,
    Owner,
    SendOptions,
    SessionRecord,
    Status,
    Thread,
)
from app.providers.base import ControlledSession, PermissionGate


class FakeControlled:
    def __init__(self, sid: str, gate: PermissionGate, provider: FakeProvider) -> None:
        self.id = sid
        self.gate = gate
        self.provider = provider
        self.sent: list[tuple[str, SendOptions]] = []
        self.aborted = False
        self.released = False

    async def send(self, prompt: str, options: SendOptions) -> None:
        if self.provider.fail_send:
            raise RuntimeError("send boom")
        self.sent.append((prompt, options))
        self.gate.emit({"event": "turn.start", "working": True})

    async def abort(self) -> None:
        self.aborted = True

    async def set_mode(self, mode: str) -> None:
        pass

    async def release(self) -> str:
        self.released = True
        self.provider.owner = None
        return f"fake --resume {self.id}"


class FakeProvider:
    id = "fake"
    capabilities = Capabilities()

    def __init__(self) -> None:
        self.owner: Owner = None
        self.created: list[FakeControlled] = []
        self.start_delay: Any = None  # an asyncio.Event the test can hold start-up on
        self.fail_create = False
        self.fail_send = False

    def scan(self, known: dict[str, int]) -> Iterable[SessionRecord]:
        return []

    def session_ids(self) -> set[str]:
        return set()

    def thread(self, sid: str) -> Thread:
        return Thread()

    def status(self, sid: str) -> Status:
        return Status(owner=self.owner)

    def version(self, sid: str) -> str:
        return "0-I"

    async def catalog(self, cwd: str) -> Catalog:
        return Catalog(models=[{"id": "m1"}])

    async def create(self, spec: NewSession, gate: PermissionGate) -> ControlledSession:
        if self.start_delay is not None:
            await self.start_delay.wait()
        if self.fail_create:
            raise RuntimeError("boom")
        controlled = FakeControlled(spec.session_id, gate, self)
        self.created.append(controlled)
        self.owner = "web"
        return controlled

    async def take_over(self, sid: str, gate: PermissionGate) -> ControlledSession:
        controlled = FakeControlled(sid, gate, self)
        self.created.append(controlled)
        self.owner = "web"
        return controlled

    async def run_once(self, job: JobRun) -> str:
        return ""
