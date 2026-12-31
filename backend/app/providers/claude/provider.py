"""``ClaudeProvider``: the Claude Code implementation of ``SessionProvider`` (read path only)."""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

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
from .control import ClaudeControlled, ClientFactory, build_options, default_client_factory
from .jobs import run_job
from .live import read_ownership, session_status
from .mcp_tools import list_tools
from .store import append_title, find_transcript, read_meta, transcript_files
from .thread import latest_subagent_mtime_ns, parse_transcript

_NOT_YET = "Claude control is built in milestone 4"


def default_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser()


class ClaudeProvider:
    id = "claude"
    # v1: no steering, compaction, agent switching or context tier; effort is set at start only.
    capabilities = Capabilities()

    def __init__(
        self,
        home: Path | None = None,
        *,
        client_factory: ClientFactory = default_client_factory,
        env: dict[str, str] | None = None,
        cli_path: str | None = None,
    ) -> None:
        self.home = home if home is not None else default_home()
        self._catalog_home: Path | None = None  # picker folder override (see app.catalog_homes)
        self._client_factory = client_factory
        self._env = env or {}
        self._cli_path = cli_path

    def _transcript(self, sid: str) -> Path | None:
        if not is_valid_session_id(sid):  # never build a path from unchecked input
            raise ValueError("invalid session id")
        return find_transcript(self.home, sid)

    def session_ids(self) -> set[str]:
        return {sid for sid, _ in transcript_files(self.home)}

    def scan(self, known: dict[str, int]) -> Iterable[SessionRecord]:
        for sid, path in transcript_files(self.home):
            try:
                mtime = path.stat().st_mtime_ns
            except OSError:
                continue
            if known.get(sid) == mtime:
                continue
            meta = read_meta(sid, path)
            if meta is None:
                continue
            yield SessionRecord(
                provider=self.id,
                id=sid,
                cwd=meta.cwd,
                repository=Path(meta.cwd).name if meta.cwd else "",  # Claude records no repo
                branch=meta.branch,
                title=meta.title,
                created_at=meta.created_at,
                updated_at=meta.updated_at,
                source_mtime=meta.mtime_ns,
            )

    def thread(self, sid: str) -> Thread:
        path = self._transcript(sid)
        return parse_transcript(path) if path is not None else Thread()

    def status(self, sid: str) -> Status:
        try:
            return session_status(self.home, sid, self._transcript(sid))
        except ValueError:
            return Status(owner="cli")  # fail closed

    def version(self, sid: str) -> str:
        path = self._transcript(sid)
        return version_token(self.status(sid), path, latest_subagent_mtime_ns(path) if path else 0)

    def set_catalog_home(self, path: Path | None) -> None:
        self._catalog_home = path

    def catalog_counts(self) -> dict[str, int]:
        cat = read_catalog(self._catalog_home or self.home, "")
        return {"agents": len(cat.agents), "prompts": len(cat.prompts), "skills": len(cat.skills)}

    async def catalog(self, cwd: str) -> Catalog:
        return read_catalog(self._catalog_home or self.home, cwd)

    async def create(self, spec: NewSession, gate: PermissionGate) -> ControlledSession:
        options = build_options(
            cwd=spec.cwd,
            gate=gate,
            session_id=spec.session_id or None,
            model=spec.model,
            effort=spec.effort,
            env=self._env,
            cli_path=self._cli_path,
        )
        client = self._client_factory(options)
        await client.connect()
        return ClaudeControlled(spec.session_id, client, gate, spec.name.strip(), self._set_title)

    def _set_title(self, sid: str, title: str) -> bool:
        """Name the session once its transcript exists. False means "not yet, try again"."""
        path = self._transcript(sid)
        if path is None:
            return False
        try:
            append_title(path, sid, title)
        except OSError:
            return False
        return True

    async def take_over(self, sid: str, gate: PermissionGate) -> ControlledSession:
        # Undocumented status files: refuse take-over if they are unreadable or from an old version.
        if not read_ownership(self.home).supported:
            raise ControlError(
                409, "Claude Code status data is unreadable or from an unsupported version"
            )
        path = self._transcript(sid)
        meta = read_meta(sid, path) if path is not None else None
        if meta is None or not meta.cwd:
            raise ControlError(404, "session transcript not found")
        options = build_options(
            cwd=meta.cwd, gate=gate, resume=sid, env=self._env, cli_path=self._cli_path
        )
        client = self._client_factory(options)
        await client.connect()
        return ClaudeControlled(sid, client, gate)

    async def list_mcp_tools(self, server: str, cwd: str) -> list[McpTool]:
        return await list_tools(server, cwd, self._client_factory, self._env, self._cli_path)

    async def run_once(self, job: JobRun) -> str:
        return await run_job(job, self._client_factory, self._env, self._cli_path)
