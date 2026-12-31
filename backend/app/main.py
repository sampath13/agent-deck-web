"""FastAPI app: Host check on every route, read API, static frontend.

C# note: ``create_app`` is a factory, the same idea as building a ``WebApplication`` in
``Program.cs``; tests call it with temp folders. ``app.add_middleware`` is ``app.UseXxx()``, and
middleware added here wraps *every* route, including the static-file catch-all.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.catalog_homes import CatalogHomes
from app.control import ControlManager
from app.control_api import make_router
from app.folders import FolderPicker
from app.indexer import Indexer, SearchIndex
from app.jobs.cache import JobCache
from app.jobs.runner import JobRunner
from app.native_picker import pick_folder
from app.perms import AskPolicy
from app.pins import Pins
from app.providers.base import SessionProvider
from app.read_api import make_read_router
from app.registry import load_providers
from app.static import mount_frontend

ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
REPO_ROOT = Path(__file__).resolve().parents[2]


def create_app(
    providers: dict[str, SessionProvider] | None = None,
    *,
    config_path: Path | None = None,
    frontend_dist: Path | None = None,
    data_dir: Path | None = None,
    run_indexer: bool = True,
    ask_rules_path: Path | None = None,
    job_config_dir: Path | None = None,
    folder_picker: FolderPicker | None = None,
    index_interval: float = 10.0,
) -> FastAPI:
    skipped: dict[str, str] = {}
    if providers is None:
        providers, skipped = load_providers(config_path or REPO_ROOT / "config" / "providers.json")
    dist = frontend_dist if frontend_dist is not None else REPO_ROOT / "frontend" / "dist"

    data = data_dir if data_dir is not None else REPO_ROOT / "data"
    jobs_dir = data / "jobs"
    index = SearchIndex(data / "index.db")
    indexer = Indexer(index, providers)
    pins = Pins(data / "pins.json")
    homes = CatalogHomes(data / "settings.json")
    homes.apply(providers, homes.load())  # a saved picker folder takes effect at startup
    policy = AskPolicy.load(
        ask_rules_path if ask_rules_path is not None else REPO_ROOT / "backend" / "ask-rules.json"
    )
    manager = ControlManager(providers, policy)
    jobs = JobRunner(
        providers,
        job_config_dir if job_config_dir is not None else REPO_ROOT / "config" / "jobs",
        JobCache(data / "cache"),
        jobs_dir,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(indexer.loop(index_interval)) if run_indexer else None
        watcher = asyncio.create_task(manager.loop()) if run_indexer else None
        scheduler = asyncio.create_task(jobs.loop()) if run_indexer else None
        yield
        for t in (task, watcher, scheduler):
            if t is not None:
                t.cancel()
                with suppress(asyncio.CancelledError):
                    await t
        await jobs.shutdown()
        await manager.shutdown()

    app = FastAPI(
        title="Agent Sessions UI",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.indexer = indexer
    app.state.manager = manager
    app.state.jobs = jobs
    app.include_router(
        make_router(
            providers,
            index,
            pins,
            manager,
            policy,
            jobs,
            jobs_dir,
            folder_picker or pick_folder,
            homes,
        )
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

    app.include_router(
        make_read_router(
            providers, index, pins, jobs_dir, skipped, manager.modes, manager.stubs, manager.notice
        )
    )
    mount_frontend(app, dist)

    return app


def app_factory() -> FastAPI:
    """Entry point for ``uvicorn app.main:app_factory --factory``."""
    return create_app()
