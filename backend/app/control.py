"""Web control of sessions: the permission gate, the event bus and the ``ControlManager``.

Core rules enforced here, whatever the provider:
* A session held by anything other than this app's own runtimes is read-only (take-over -> 409).
* Ask-list operations (and managed/sandbox-bypass requests) ALWAYS become a card for a human.
  "Allow all" only auto-approves the rest.
* If ownership cannot be read, the provider reports ``cli`` and take-over is refused (fail closed).

C# note: ``asyncio`` is Python's ``async/await`` with a single event loop; an ``asyncio.Future``
is a ``TaskCompletionSource`` and ``asyncio.Queue`` is a ``Channel<T>``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from app.errors import ControlError
from app.events import EventBus
from app.failure_text import describe_failure
from app.folders import FolderCheck, check_folder
from app.gate import MODES, SessionGate
from app.held_stub import DEFAULT_TITLE, HeldStub
from app.ids import is_valid_session_id
from app.models import NewSession, SendOptions
from app.perms import AskPolicy
from app.providers.base import ControlledSession, SessionProvider

log = logging.getLogger(__name__)

KEEPALIVE_S = 15.0
WATCH_INTERVAL_S = 3.0
NOTICE_TTL_S = 3600.0  # how long the page keeps explaining a release
START_TIMEOUT_S = 180.0  # a cold start can be slow, but never "starting" for ever


@dataclass(slots=True)
class Held:
    provider: str
    sid: str
    gate: SessionGate
    cwd: str = ""
    name: str = ""
    spec: NewSession | None = None  # what was asked for, so a failed start can be retried as is
    created_at: str = field(default_factory=lambda: _utc_now())
    state: str = "starting"  # starting | ready | failed
    error: str = ""
    started: float = field(default_factory=time.monotonic)
    controlled: ControlledSession | None = None
    task: asyncio.Task[None] | None = None


class ControlManager:
    def __init__(
        self,
        providers: dict[str, SessionProvider],
        policy: AskPolicy,
        start_timeout: float = START_TIMEOUT_S,
    ) -> None:
        self.providers = providers
        self.policy = policy
        self.start_timeout = start_timeout
        self.held: dict[tuple[str, str], Held] = {}
        self._notices: dict[tuple[str, str], dict[str, Any]] = {}

    # -- lookups ---------------------------------------------------------------------------
    def _provider(self, name: str) -> SessionProvider:
        provider = self.providers.get(name)
        if provider is None:
            raise ControlError(404, "unknown provider")
        return provider

    @staticmethod
    def _check_sid(sid: str) -> str:
        if not is_valid_session_id(sid):
            raise ControlError(400, "invalid session id")
        return sid

    def _get(self, provider: str, sid: str) -> Held:
        held = self.held.get((provider, self._check_sid(sid)))
        if held is None:
            raise ControlError(404, "session is not controlled by the web UI")
        return held

    def _ready(self, provider: str, sid: str) -> tuple[Held, ControlledSession]:
        held = self._get(provider, sid)
        if held.state == "starting":
            raise ControlError(409, "session is still starting")
        if held.state == "failed" or held.controlled is None:
            raise ControlError(409, f"session failed to start: {held.error}")
        return held, held.controlled

    def notice(self, provider: str, sid: str) -> dict[str, Any] | None:
        """Why the web let go of this session, if it did so on its own recently."""
        found = self._notices.get((provider, sid))
        if found is None:
            return None
        if time.monotonic() > found["expires"]:
            del self._notices[(provider, sid)]
            return None
        return {k: v for k, v in found.items() if k != "expires"}

    def modes(self) -> dict[tuple[str, str], str]:
        """The permission mode of every session the web currently controls."""
        return {key: held.gate.mode for key, held in self.held.items()}

    def list(self) -> list[dict[str, Any]]:
        return [
            {
                "id": h.sid,
                "provider": h.provider,
                "working": h.gate.working,
                "pending": len(h.gate.pending),
                "cwd": h.cwd,
                "mode": h.gate.mode,
                "name": h.name,
                "state": h.state,
                "error": h.error or h.gate.error,
                "starting_for": round(time.monotonic() - h.started, 1)
                if h.state == "starting"
                else 0,
            }
            for h in self.held.values()
        ]

    def stubs(self) -> Sequence[HeldStub]:
        """One entry per held session, for sessions the provider has not written to disk yet."""
        return [
            HeldStub(
                provider=h.provider,
                id=h.sid,
                title=h.name or DEFAULT_TITLE,
                cwd=h.cwd,
                mode=h.gate.mode,
                state=h.state,
                working=h.gate.working,
                created_at=h.created_at,
            )
            for h in self.held.values()
        ]

    # -- start / take over -----------------------------------------------------------------
    async def create(self, provider: str, spec: NewSession, mode: str = "manual") -> str:
        prov = self._provider(provider)
        if mode not in MODES:
            raise ControlError(400, f"mode must be one of {MODES}")
        check = check_folder(spec.cwd) if spec.cwd.strip() else FolderCheck(True, os.getcwd())
        if not check.ok:
            raise ControlError(400, check.reason)  # the UI shows this text, so make it say why
        cwd = check.path
        sid = str(uuid.uuid4())
        held = Held(provider, sid, SessionGate(self.policy, EventBus()), cwd=cwd)
        held.name, held.spec = spec.name.strip(), spec
        held.gate.mode = mode
        self.held[(provider, sid)] = held
        full = replace(spec, cwd=cwd, session_id=sid)
        # Runs on its own, not tied to the HTTP request: a cold start can take minutes and a
        # dropped browser request must not lose the session or its first prompt.
        held.task = asyncio.create_task(self._start(prov, held, full))
        return sid

    async def _start(self, prov: SessionProvider, held: Held, spec: NewSession) -> None:
        try:
            held.controlled = await asyncio.wait_for(
                prov.create(spec, held.gate), self.start_timeout
            )
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            self._fail(held, f"The agent did not start within {self.start_timeout:.0f} s.")
            return
        except Exception as exc:  # noqa: BLE001 - reported to the UI, not raised
            log.exception("session start failed")
            self._fail(held, describe_failure(exc))
            return
        held.state = "ready"
        if spec.prompt:
            try:
                await held.controlled.send(spec.prompt, SendOptions())
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                # The session itself is up and usable: only the first message failed to go out.
                log.exception("first message failed")
                held.gate.emit(
                    {"event": "turn.error", "working": False, "error": describe_failure(exc)}
                )

    @staticmethod
    def _fail(held: Held, reason: str) -> None:
        held.state, held.error = "failed", reason
        held.gate.emit({"event": "start-failed", "working": False, "error": reason})

    async def retry(self, provider: str, sid: str) -> str:
        """Start again, with the same settings, a session whose start failed. Returns the new id."""
        held = self._get(provider, sid)
        if held.state != "failed" or held.spec is None:
            raise ControlError(409, "only a session that failed to start can be retried")
        spec, mode = held.spec, held.gate.mode
        await self.release(provider, sid, reason="retried")
        return await self.create(provider, spec, mode)

    async def take_over(self, provider: str, sid: str) -> str:
        prov = self._provider(provider)
        self._check_sid(sid)
        if (provider, sid) in self.held:
            return sid
        self._notices.pop((provider, sid), None)  # a fresh take-over starts a new story
        owner = prov.status(sid).owner  # fails closed: unreadable ownership reports "cli"
        if owner == "cli":
            raise ControlError(
                409, "session is open in a terminal or IDE: exit it there, then take over"
            )
        if owner == "web":
            raise ControlError(409, "session is held by another web runtime")
        held = Held(provider, sid, SessionGate(self.policy, EventBus()))
        try:
            held.controlled = await prov.take_over(sid, held.gate)
        except ControlError:
            raise
        except NotImplementedError as exc:
            raise ControlError(501, str(exc)) from exc
        held.state = "ready"
        self.held[(provider, sid)] = held
        return sid

    # -- actions ---------------------------------------------------------------------------
    async def send(self, provider: str, sid: str, prompt: str, options: SendOptions) -> None:
        held, controlled = self._ready(provider, sid)
        if not prompt.strip():
            raise ControlError(400, "empty prompt")
        if options.steer and not held.gate.working:
            raise ControlError(409, "steer needs a running turn")
        held.gate.emit({"event": "ui.sent", "working": True})
        await controlled.send(prompt, options)

    async def abort(self, provider: str, sid: str) -> None:
        held, controlled = self._ready(provider, sid)
        held.gate.reject_all()
        await controlled.abort()

    async def set_mode(self, provider: str, sid: str, mode: str) -> dict[str, Any]:
        held = self._get(provider, sid)
        return {"mode": mode, "approved_pending": held.gate.set_mode(mode)}

    def resolve(self, provider: str, sid: str, rid: str, decision: str) -> None:
        if decision not in ("allow", "allow-session", "deny"):
            raise ControlError(400, "decision must be allow, allow-session or deny")
        if not self._get(provider, sid).gate.resolve(rid, decision):  # type: ignore[arg-type]
            raise ControlError(404, "no such pending request")

    async def release(self, provider: str, sid: str, reason: str = "released") -> dict[str, Any]:
        held = self._get(provider, sid)
        held.gate.reject_all()
        resume = ""
        if held.task is not None and not held.task.done():
            held.task.cancel()
        if held.controlled is not None:
            resume = await held.controlled.release()
        self.held.pop((provider, sid), None)
        held.gate.bus.publish({"type": "released", "reason": reason})
        return {"ok": True, "resume": resume, "permissions_reset": True}

    # -- stream ----------------------------------------------------------------------------
    async def stream(self, provider: str, sid: str) -> AsyncIterator[str]:
        held = self._get(provider, sid)
        with held.gate.bus.subscribe() as queue:
            yield _sse(held.gate.snapshot())
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), KEEPALIVE_S)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield _sse(event)
                if event.get("type") == "released":
                    return

    # -- watcher ---------------------------------------------------------------------------
    async def watch_once(self) -> None:
        """Release web sessions that a terminal or IDE has since opened (or whose ownership can
        no longer be read): the web must never keep driving a session someone else holds."""
        for (provider, sid), held in list(self.held.items()):
            if held.state != "ready":
                continue
            status = self.providers[provider].status(sid)
            if status.owner == "cli":
                # Say what happened. Releasing aborts a running turn, and that must never be silent.
                self._notices[(provider, sid)] = {
                    "kind": "opened-elsewhere",
                    "holder": status.holder,
                    "cancelled": held.gate.working or bool(held.gate.pending),
                    "at": _utc_now(),
                    "expires": time.monotonic() + NOTICE_TTL_S,
                }
                log.warning(
                    "releasing %s/%s: opened elsewhere (%s)",
                    provider,
                    sid[:8],
                    status.holder or "unknown holder",
                )
                with contextlib.suppress(Exception):
                    await self.release(provider, sid, reason="opened elsewhere")

    async def loop(self, interval: float = WATCH_INTERVAL_S) -> None:
        while True:
            await asyncio.sleep(interval)
            with contextlib.suppress(Exception):
                await self.watch_once()

    async def shutdown(self) -> None:
        for provider, sid in list(self.held):
            with contextlib.suppress(Exception):
                await self.release(provider, sid, reason="server stopping")


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event)}\n\n"
