"""``CopilotProvider``: the Copilot implementation of ``SessionProvider`` (read path only)."""

from __future__ import annotations

import os
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from app.errors import ControlError
from app.ids import is_valid_session_id
from app.mcp_tools import McpTool
from app.models import (
    Capabilities,
    Catalog,
    JobRun,
    NewSession,
    SessionRecord,
    Status,
    Thread,
)
from app.providers.base import ControlledSession, PermissionGate
from app.versioning import version_token

from .catalog import read_catalog
from .control import CopilotControlled, CopilotRuntime, make_permission_handler
from .jobs import run_job
from .live import session_status
from .mcp_tools import list_tools
from .models import ModelList
from .store import CopilotStore
from .thread import parse_events, thread_from_turns
from .timeutil import normalize_ts

_NOT_YET = "Copilot control is built in milestone 4"


def _epoch_ns(iso: str) -> int:
    try:
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1e9)
    except ValueError:
        return 0


def _iso_from_ns(ns: int) -> str:
    return datetime.fromtimestamp(ns / 1e9, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_home() -> Path:
    return Path(os.environ.get("COPILOT_HOME", "~/.copilot")).expanduser()


class CopilotProvider:
    id = "copilot"
    capabilities = Capabilities(steer=True, compact=True, switch_agent=True, context_tier=True)

    def __init__(self, home: Path | None = None, *, runtime: CopilotRuntime | None = None) -> None:
        self.home = home if home is not None else default_home()
        self._catalog_home: Path | None = None  # picker folder override (see app.catalog_homes)
        self._store = CopilotStore(self.home)
        self._runtime = runtime if runtime is not None else CopilotRuntime()
        self._models = ModelList(self._runtime)

    # -- helpers ---------------------------------------------------------------------------
    def _session_dir(self, sid: str) -> Path:
        if not is_valid_session_id(sid):  # never build a path from unchecked input
            raise ValueError("invalid session id")
        return self.home / "session-state" / sid

    def _events_file(self, sid: str) -> Path:
        return self._session_dir(sid) / "events.jsonl"

    # -- SessionProvider -------------------------------------------------------------------
    def _workspace(self, sid: str) -> dict[str, Any]:
        """Flat keys from ``workspace.yaml`` (empty if missing or broken). ``safe_load`` never
        runs code, unlike ``yaml.load`` with the default loader."""
        try:
            loaded = yaml.safe_load((self._session_dir(sid) / "workspace.yaml").read_text("utf-8"))
        except (OSError, ValueError, yaml.YAMLError):
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def _state_ids(self) -> set[str]:
        root = self.home / "session-state"
        try:
            return {p.name for p in root.iterdir() if p.is_dir() and is_valid_session_id(p.name)}
        except OSError:
            return set()

    def session_ids(self) -> set[str]:
        store_ids = {
            str(r["id"]) for r in self._store.sessions() if is_valid_session_id(str(r["id"]))
        }
        # Folders with a workspace.yaml but no store row yet (a brand-new live session).
        extra = {
            i for i in self._state_ids() if (self._session_dir(i) / "workspace.yaml").is_file()
        }
        return store_ids | extra

    def scan(self, known: dict[str, int]) -> Iterable[SessionRecord]:
        in_store: set[str] = set()
        for row in self._store.sessions():
            sid = str(row["id"])
            if not is_valid_session_id(sid):
                continue
            in_store.add(sid)
            events = self._events_file(sid)
            # With no event log, the store's own updated_at is the change signal.
            mtime = events.stat().st_mtime_ns if events.is_file() else _epoch_ns(row["updated_at"])
            if known.get(sid) == mtime:
                continue
            yield SessionRecord(
                provider=self.id,
                id=sid,
                cwd=str(row.get("cwd") or ""),
                repository=str(row.get("repository") or ""),
                branch=str(row.get("branch") or ""),
                title=str(row.get("summary") or ""),
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                source_mtime=mtime,
            )
        # "Stub" sessions: live in a terminal or the web but not yet written to the store.
        for sid in self._state_ids() - in_store:
            ws = self._workspace(sid)
            events = self._events_file(sid)
            if not ws or not events.is_file():
                continue
            mtime = events.stat().st_mtime_ns
            if known.get(sid) == mtime:
                continue
            created = normalize_ts(str(ws.get("created_at", "")))
            updated = normalize_ts(str(ws.get("updated_at", ""))) or _iso_from_ns(mtime)
            yield SessionRecord(
                provider=self.id,
                id=sid,
                cwd=str(ws.get("cwd") or ""),
                repository=str(ws.get("repository") or ""),
                branch=str(ws.get("branch") or ""),
                title=str(ws.get("summary") or ws.get("name") or ""),
                created_at=created or updated,
                updated_at=updated,
                source_mtime=mtime,
            )

    def thread(self, sid: str) -> Thread:
        events = self._events_file(sid)
        thread = (
            parse_events(events) if events.is_file() else thread_from_turns(self._store.turns(sid))
        )
        thread.files = self._store.files(sid)
        thread.refs = self._store.refs(sid)
        thread.checkpoints = self._store.checkpoints(sid)
        return thread

    def status(self, sid: str) -> Status:
        try:
            return session_status(self._session_dir(sid))
        except ValueError:
            return Status(owner="cli")  # fail closed

    def version(self, sid: str) -> str:
        return version_token(self.status(sid), self._events_file(sid))

    def set_catalog_home(self, path: Path | None) -> None:
        self._catalog_home = path

    def catalog_counts(self) -> dict[str, int]:
        cat = read_catalog(self._catalog_home or self.home, "", [])
        return {"agents": len(cat.agents), "prompts": len(cat.prompts), "skills": len(cat.skills)}

    async def catalog(self, cwd: str) -> Catalog:
        """Models come from the runtime (a failure is reported as an error, spec 4.6); agents and
        prompts are read from the folders."""
        return read_catalog(self._catalog_home or self.home, cwd, await self._models.get())

    async def create(self, spec: NewSession, gate: PermissionGate) -> ControlledSession:
        client = await self._runtime.client()
        kwargs: dict[str, Any] = {
            "session_id": spec.session_id or None,
            "working_directory": spec.cwd,
            "permissions": {"on_request": make_permission_handler(gate), "mode": "manual"},
            "enable_config_discovery": True,  # agents, skills and MCP servers load as in the CLI
        }
        if spec.model:
            kwargs["model"] = spec.model
        if spec.name:
            kwargs["name"] = spec.name
        inference = {
            k: v for k, v in (("reasoning_effort", spec.effort), ("context_tier", spec.tier)) if v
        }
        if inference:
            kwargs["inference"] = inference
        if spec.agent:
            kwargs["agents"] = {"selected": spec.agent}
        session = await client.create_session(**kwargs)
        return CopilotControlled(spec.session_id, session, gate)

    async def take_over(self, sid: str, gate: PermissionGate) -> ControlledSession:
        # Ownership was checked by the core (the lock pid, not the live status). Resuming makes the
        # runtime manual; if it cannot confirm that, do not keep the session.
        client = await self._runtime.client()
        session = await client.resume_session(
            self._session_dir(sid).name,
            permissions={"on_request": make_permission_handler(gate), "mode": "manual"},
            enable_config_discovery=True,
        )
        result = getattr(session, "permission_mode_result", None)
        applied = getattr(result, "applied", True) if result is not None else True
        if not applied:
            await session.disconnect()
            raise ControlError(409, "could not reset the runtime to manual permission mode")
        return CopilotControlled(sid, session, gate)

    async def list_mcp_tools(self, server: str, cwd: str) -> list[McpTool]:
        return await list_tools(self._runtime, server, cwd)

    async def run_once(self, job: JobRun) -> str:
        return await run_job(self._runtime, job)
