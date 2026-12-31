"""Read-only API: health, providers, the session list, and one session's thread and export."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse

from app.changes import summarize_changes
from app.export import thread_to_markdown
from app.held_stub import HeldStub, held_meta
from app.ids import is_valid_session_id
from app.indexer import SearchIndex
from app.listing import BadQuery, ListParams, filter_values, list_sessions
from app.pins import Pins
from app.providers.base import SessionProvider
from app.stats import compute_stats


def make_read_router(
    providers: dict[str, SessionProvider],
    index: SearchIndex,
    pins: Pins,
    jobs_dir: Path,
    skipped: dict[str, str],
    modes: Callable[[], dict[tuple[str, str], str]],
    stubs: Callable[[], Sequence[HeldStub]] = lambda: (),
    notice: Callable[[str, str], dict[str, Any] | None] = lambda provider, sid: None,
) -> APIRouter:
    router = APIRouter(prefix="/api")

    def provider_or_404(name: str) -> SessionProvider:
        provider = providers.get(name)
        if provider is None:
            raise HTTPException(404, "unknown provider")
        return provider

    def checked_id(sid: str) -> str:
        if not is_valid_session_id(sid):
            raise HTTPException(400, "invalid session id")
        return sid

    @router.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/providers")
    def list_providers() -> dict[str, Any]:
        return {
            "providers": [
                {"id": p.id, "capabilities": asdict(p.capabilities)} for p in providers.values()
            ],
            "skipped": skipped,
        }

    @router.get("/sessions")
    def sessions(
        q: str = "",
        provider: str = "",
        repository: str = "",
        branch: str = "",
        date_from: str = "",
        date_to: str = "",
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> dict[str, Any]:
        params = ListParams(q, provider, repository, branch, date_from, date_to, limit, offset)
        try:
            return list_sessions(index, providers, pins.all(), jobs_dir, params, modes(), stubs())
        except BadQuery as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.get("/filters")
    def filters() -> dict[str, list[str]]:
        return filter_values(index, providers, jobs_dir)

    @router.get("/sessions/{provider}/{sid}")
    def get_session(provider: str, sid: str) -> dict[str, Any]:
        p = provider_or_404(provider)
        checked_id(sid)
        thread = p.thread(sid)
        status = p.status(sid)
        row = index.get(p.id, sid)
        meta = (
            {
                k: row[k]
                for k in ("title", "cwd", "repository", "branch", "created_at", "updated_at")
            }
            if row
            else held_meta(p.id, sid, stubs())
        )
        return {
            "provider": p.id,
            "id": sid,
            "notice": notice(p.id, sid),  # why the web released this session, or None
            "session": meta,  # None until the indexer (or a held stub) knows the session
            "status": asdict(status),
            "pinned": f"{p.id}:{sid}" in pins.all(),
            "thread": asdict(thread),
            "stats": compute_stats(
                thread, *(meta["created_at"], meta["updated_at"]) if meta else ("", "")
            ),
            "changes": summarize_changes(thread.turns),
            "source": thread.source,
            "version": p.version(sid),
        }

    @router.get("/sessions/{provider}/{sid}/version")
    def get_version(provider: str, sid: str) -> dict[str, str]:
        p = provider_or_404(provider)
        return {"version": p.version(checked_id(sid))}

    @router.get("/sessions/{provider}/{sid}/export.md")
    def export_md(provider: str, sid: str) -> PlainTextResponse:
        p = provider_or_404(provider)
        checked_id(sid)
        body = thread_to_markdown(sid, p.thread(sid))
        return PlainTextResponse(
            body,
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{sid}.md"'},
        )

    return router
