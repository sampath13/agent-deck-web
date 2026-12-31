"""Run a job: shard the work across throwaway agent sessions, merge, cache. Never loses good data.

* A failed refresh keeps the previous cache (acceptance criterion 6) and retries after 5 minutes.
* If any base shard fails the whole refresh fails; if an *enrich* pass fails the base data is
  still cached.
* A refresh that returns far fewer items than the cache is refused (the known gap in the spec).
* One refresh per job at a time (single-flight).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from app.jobs.cache import JobCache
from app.jobs.config import JobConfig, JobConfigError, Pass, job_names, load_config
from app.jobs.servers import resolve_allow
from app.jobs.text import parse_items, render
from app.models import JobRun
from app.providers.base import SessionProvider

log = logging.getLogger(__name__)

RETRY_AFTER_FAILURE_S = 300
FIRST_TICK_S = 20
TICK_S = 60
MIN_ITEMS_FOR_RATIO_CHECK = 10


@dataclass(slots=True)
class JobState:
    running_since: float | None = None
    error: str = ""
    retry_at: float = 0.0
    task: asyncio.Task[None] | None = None
    refused: list[str] = field(default_factory=list)  # tools turned down in the last refresh


def merge_rows(
    base: list[dict[str, Any]],
    extra: list[dict[str, Any]],
    on: str,
    *,
    add_unmatched: bool = True,
) -> list[dict[str, Any]]:
    """Merge ``extra`` rows into ``base`` by the ``on`` key.

    Shards of the base pass add their rows (``add_unmatched=True``). An enrich pass only adds
    fields to rows that exist, so a stray enrich row never becomes a half-empty item.
    """
    index = {row[on]: row for row in base if on in row}
    out = list(base)
    for row in extra:
        key = row.get(on)
        if key is not None and key in index:
            index[key].update(row)
        elif add_unmatched:
            out.append(row)
            if key is not None:
                index[key] = row
    return out


class JobRunner:
    def __init__(
        self,
        providers: dict[str, SessionProvider],
        config_dir: Path,
        cache: JobCache,
        jobs_dir: Path,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.providers = providers
        self.config_dir = config_dir
        self.cache = cache
        self.jobs_dir = jobs_dir
        self._clock = clock
        self.states: dict[str, JobState] = {}
        self._semaphore: asyncio.Semaphore | None = None  # process-wide, from the first job run

    def state(self, name: str) -> JobState:
        return self.states.setdefault(name, JobState())

    # -- passes ----------------------------------------------------------------------------
    def _template(self, pass_: Pass) -> str:
        return (self.config_dir / pass_.prompt_file).read_text(encoding="utf-8")

    async def _run_shard(
        self,
        cfg: JobConfig,
        provider: SessionProvider,
        template: str,
        shard: dict[str, Any],
        refused: set[str],
    ) -> list[dict[str, Any]]:
        assert self._semaphore is not None
        prompt = render(template, {**cfg.vars, **shard})
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        run = JobRun(
            name=cfg.name,
            prompt=prompt,
            model=cfg.model,
            cwd=str(self.jobs_dir),
            allow=cfg.allow,
            effort=cfg.effort,
            timeout_seconds=cfg.timeout_seconds,
            refused=refused,
        )
        async with self._semaphore:
            answer = await asyncio.wait_for(provider.run_once(run), cfg.timeout_seconds)
        return parse_items(answer, cfg.result_key)

    async def _run_pass(
        self, cfg: JobConfig, provider: SessionProvider, pass_: Pass, refused: set[str]
    ) -> list[dict[str, Any]]:
        template = self._template(pass_)
        results = await asyncio.gather(
            *(self._run_shard(cfg, provider, template, s, refused) for s in pass_.shards)
        )
        return [row for rows in results for row in rows]

    # -- refresh ---------------------------------------------------------------------------
    async def run_refresh(self, name: str) -> None:
        """One full refresh. Raises on failure (callers record it); never touches the cache then."""
        cfg = load_config(self.config_dir, name)
        provider = self.providers.get(cfg.provider)
        if provider is None:
            raise RuntimeError(f"provider '{cfg.provider}' is not available")
        cfg = replace(cfg, allow=resolve_allow(cfg, self.providers))
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(cfg.max_parallel)
        refused: set[str] = set()
        try:
            await self._fetch(name, cfg, provider, refused)
        finally:
            self.state(name).refused = sorted(refused)

    async def _fetch(
        self, name: str, cfg: JobConfig, provider: SessionProvider, refused: set[str]
    ) -> None:
        started = self._clock()
        rows = await self._run_pass(cfg, provider, cfg.base, refused)
        items = merge_rows([], rows, cfg.id_field)
        for extra in cfg.enrich:
            try:
                rows = await self._run_pass(cfg, provider, extra, refused)
                items = merge_rows(items, rows, extra.merge_on, add_unmatched=False)
            except Exception:  # noqa: BLE001 - enrich is optional: keep the base data
                log.exception("enrich pass failed for %s", name)
        if refused and not items:
            # "No items" from an agent that was blocked is not an empty backlog.
            raise RuntimeError("no items, and the job was refused tools it tried to use")
        self._check_complete(name, cfg, len(items))
        self.cache.write(name, self._clock(), round(self._clock() - started, 2), items)

    def _check_complete(self, name: str, cfg: JobConfig, new_count: int) -> None:
        old = self.cache.read(name)
        old_count = len(old["items"]) if old else 0
        if old_count >= MIN_ITEMS_FOR_RATIO_CHECK and new_count < old_count * cfg.min_ratio:
            raise RuntimeError(
                f"refresh returned {new_count} items, cache has {old_count}: refused"
            )

    async def _guarded(self, name: str) -> None:
        state = self.state(name)
        try:
            await self.run_refresh(name)
            state.error, state.retry_at = "", 0.0
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - recorded for the UI; old data stays
            log.warning("job %s refresh failed: %s", name, type(exc).__name__)
            state.error = f"{type(exc).__name__}: {exc}"[:300]
            state.retry_at = self._clock() + RETRY_AFTER_FAILURE_S
        finally:
            state.running_since, state.task = None, None

    def start_refresh(self, name: str) -> bool:
        """Start a background refresh. False if one is already running (single-flight)."""
        state = self.state(name)
        if state.task is not None and not state.task.done():
            return False
        state.running_since = self._clock()
        state.task = asyncio.create_task(self._guarded(name))
        return True

    async def forget(self, name: str) -> None:
        """Stop a running refresh and drop the job's state and cached items."""
        state = self.states.pop(name, None)
        if state is not None and state.task is not None:
            state.task.cancel()
            # Wait for it to end, so it cannot write the cache back after the delete.
            await asyncio.wait([state.task])
        self.cache.delete(name)

    # -- scheduler -------------------------------------------------------------------------
    def next_auto_refresh(self, name: str, refresh_minutes: int) -> float | None:
        state = self.state(name)
        if state.retry_at:
            return state.retry_at
        cached = self.cache.read(name)
        return cached["fetched_at"] + refresh_minutes * 60 if cached else None

    def tick(self) -> list[str]:
        """Start every job that is due. Returns the names started."""
        started = []
        now = self._clock()
        for name in job_names(self.config_dir):
            try:
                cfg = load_config(self.config_dir, name)
            except (JobConfigError, KeyError):
                continue
            due = self.next_auto_refresh(name, cfg.refresh_minutes)
            if (due is None or now >= due) and self.start_refresh(name):
                started.append(name)
        return started

    async def loop(self) -> None:
        await asyncio.sleep(FIRST_TICK_S)
        while True:
            with contextlib.suppress(Exception):
                self.tick()
            await asyncio.sleep(TICK_S)

    async def shutdown(self) -> None:
        for state in self.states.values():
            if state.task is not None:
                state.task.cancel()
