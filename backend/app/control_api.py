"""``/api/control/*``: everything that changes state. Guarded against cross-site requests.

Defence in depth on top of the Host check: a browser page on another site can still send a
request to 127.0.0.1, so non-GET requests must carry a custom header (which a cross-site form
cannot add without a CORS preflight that we never grant) and any Origin must be loopback.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.catalog_homes import CatalogHomes
from app.control import ControlManager
from app.errors import ControlError
from app.folders import FolderPicker
from app.folders_api import add_folder_routes
from app.ids import is_valid_session_id
from app.indexer import SearchIndex
from app.jobs.runner import JobRunner
from app.jobs_api import add_job_routes
from app.models import NewSession, SendOptions
from app.perms import AskPolicy
from app.pins import Pins
from app.providers.base import SessionProvider
from app.settings_api import add_settings_routes

CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "agent-ui"
_LOOPBACK = {"localhost", "127.0.0.1"}


def guard(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is not None and urlparse(origin).hostname not in _LOOPBACK:
        raise HTTPException(403, "origin not allowed")
    if request.method != "GET" and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(403, f"missing {CSRF_HEADER} header")


class PinBody(BaseModel):
    pinned: bool


class NewSessionBody(BaseModel):
    provider: str
    cwd: str = ""
    model: str = ""
    name: str = ""
    prompt: str = ""
    effort: str = ""
    tier: str = ""
    agent: str = ""
    mode: str = "manual"


class SendBody(BaseModel):
    prompt: str
    steer: bool = False
    model: str = ""
    effort: str = ""
    tier: str = ""
    agent: str = ""
    compact: bool = False


class ModeBody(BaseModel):
    mode: str


class DecisionBody(BaseModel):
    decision: str


T = TypeVar("T")


async def _wrap(call: Awaitable[T]) -> T:
    """Turn a ``ControlError`` into the ``{detail}`` HTTP error the UI expects."""
    try:
        return await call
    except ControlError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


def _sync(fn: Callable[[], T]) -> T:
    try:
        return fn()
    except ControlError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


def make_router(
    providers: dict[str, SessionProvider],
    index: SearchIndex,
    pins: Pins,
    manager: ControlManager,
    policy: AskPolicy,
    jobs: JobRunner,
    jobs_dir: Path,
    picker: FolderPicker,
    homes: CatalogHomes,
) -> APIRouter:
    router = APIRouter(prefix="/api/control", dependencies=[Depends(guard)])

    @router.post("/sessions/{provider}/{sid}/pin")
    def pin(provider: str, sid: str, body: PinBody) -> dict[str, object]:
        if provider not in providers:
            raise HTTPException(404, "unknown provider")
        if not is_valid_session_id(sid):
            raise HTTPException(400, "invalid session id")
        if not index.has(provider, sid):
            raise HTTPException(404, "unknown session")
        pins.set(provider, sid, body.pinned)
        return {"id": sid, "pinned": body.pinned}

    @router.get("/ask-rules")
    def ask_rules() -> dict[str, list[str]]:
        return {"rules": policy.describe()}

    @router.get("/catalog")
    async def catalog(provider: str, cwd: str = "") -> dict[str, Any]:
        prov = providers.get(provider)
        if prov is None:
            raise HTTPException(404, "unknown provider")
        try:
            cat = await prov.catalog(cwd)
        except NotImplementedError as exc:
            raise HTTPException(501, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - spec: a failed catalog is a 500
            raise HTTPException(500, f"catalog failed: {type(exc).__name__}") from exc
        return {
            "models": cat.models,
            "agents": cat.agents,
            "prompts": cat.prompts,
            "skills": cat.skills,
            "settings": cat.settings,
        }

    @router.get("/sessions")
    def list_held() -> list[dict[str, Any]]:
        return manager.list()

    @router.post("/sessions")
    async def create_session(body: NewSessionBody) -> dict[str, str]:
        spec = NewSession(
            cwd=body.cwd,
            model=body.model,
            name=body.name,
            prompt=body.prompt,
            effort=body.effort,
            tier=body.tier,
            agent=body.agent,
            mode=body.mode,
        )
        return {"id": await _wrap(manager.create(body.provider, spec, body.mode))}

    @router.post("/sessions/{provider}/{sid}/retry")
    async def retry(provider: str, sid: str) -> dict[str, str]:
        return {"id": await _wrap(manager.retry(provider, sid))}

    @router.post("/sessions/{provider}/{sid}/take-over")
    async def take_over(provider: str, sid: str) -> dict[str, str]:
        return {"id": await _wrap(manager.take_over(provider, sid))}

    @router.post("/sessions/{provider}/{sid}/send")
    async def send(provider: str, sid: str, body: SendBody) -> dict[str, bool]:
        options = SendOptions(
            steer=body.steer,
            model=body.model,
            effort=body.effort,
            tier=body.tier,
            agent=body.agent,
            compact=body.compact,
        )
        await _wrap(manager.send(provider, sid, body.prompt, options))
        return {"ok": True}

    @router.post("/sessions/{provider}/{sid}/abort")
    async def abort(provider: str, sid: str) -> dict[str, bool]:
        await _wrap(manager.abort(provider, sid))
        return {"ok": True}

    @router.post("/sessions/{provider}/{sid}/release")
    async def release(provider: str, sid: str) -> dict[str, Any]:
        return await _wrap(manager.release(provider, sid))

    @router.post("/sessions/{provider}/{sid}/permission-mode")
    async def permission_mode(provider: str, sid: str, body: ModeBody) -> dict[str, Any]:
        return await _wrap(manager.set_mode(provider, sid, body.mode))

    # async: resolving the waiting asyncio future must happen on the event loop thread.
    @router.post("/sessions/{provider}/{sid}/permissions/{rid}")
    async def decide(provider: str, sid: str, rid: str, body: DecisionBody) -> dict[str, bool]:
        _sync(lambda: manager.resolve(provider, sid, rid, body.decision))
        return {"ok": True}

    @router.get("/sessions/{provider}/{sid}/stream")
    def stream(provider: str, sid: str) -> StreamingResponse:
        _sync(lambda: manager._get(provider, sid))  # 404 before the stream starts
        return StreamingResponse(manager.stream(provider, sid), media_type="text/event-stream")

    add_job_routes(router, jobs)
    add_folder_routes(router, index, jobs_dir, picker)
    add_settings_routes(router, providers, homes)
    return router
