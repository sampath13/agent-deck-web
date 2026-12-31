"""Job framework: config, text helpers, the read-time view, and the runner (criterion 6)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from app.jobs.cache import JobCache
from app.jobs.config import JobConfigError, job_names, load_config, parse_config
from app.jobs.runner import RETRY_AFTER_FAILURE_S, JobRunner, merge_rows
from app.jobs.text import parse_items, render
from app.jobs.view import build_view
from app.models import JobRun
from tests.fakes import FakeProvider

CONFIG: dict[str, Any] = {
    "title": "Items",
    "model": "cheap",
    "prompt_file": "main.prompt.md",
    "timeout_seconds": 5,
    "max_parallel": 2,
    "refresh_minutes": 30,
    "vars": {"site": "tracker.example.com", "query": "all"},
    "shards": [{"query": "open"}, {"query": "closed"}],
    "enrich": [{"prompt_file": "extra.prompt.md", "merge_on": "key"}],
    "allow": ["mcp:tracker/tracker-*"],
    "groups": [
        {"id": "doing", "label": "Doing"},
        {"id": "todo", "label": "To do"},
        {"id": "done", "label": "Done"},
    ],
    "rules": [
        {"group": "doing", "status": ["In Progress"]},
        {"group": "done", "status_category": ["Done"]},
    ],
    "default_group": "todo",
    "derive": [{"field": "project", "from": "key", "pattern": "^([A-Z]+)-"}],
    "sort": {"field": "updated", "descending": True},
    "subgroup": {
        "id_field": "parent", "title_field": "parent_title", "type_field": "parent_type",
        "stop_type": "Epic", "self_when_type": "Epic", "drop_empty_self": True, "hide_self": True,
    },
    "columns": [{"field": "key", "label": "Key", "link": True}],
    "ui": {"item_url": "https://{{site}}/browse/{{key}}"},
}  # fmt: skip


def item(key: str, status: str = "To Do", **kw: Any) -> dict[str, Any]:
    return {"key": key, "title": f"Title {key}", "status": status, "updated": "2025-01-01", **kw}


def write_job(folder: Path, name: str = "work", cfg: dict[str, Any] | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(cfg or CONFIG))
    (folder / "main.prompt.md").write_text("Fetch {{site}}: {{query}}")
    (folder / "extra.prompt.md").write_text("Extra fields")
    return folder


# --- text ------------------------------------------------------------------------------------
def test_render_substitutes_and_leaves_unknowns() -> None:
    assert render("a {{x}} b {{ y }} {{z}}", {"x": 1, "y": "two"}) == "a 1 b two {{z}}"


@pytest.mark.parametrize(
    "answer",
    [
        '[{"key": "A-1"}]',
        'Here you go:\n```json\n[{"key": "A-1"}]\n```\nDone.',
        'Sure! [{"key": "A-1"}] hope that helps',
        '{"items": [{"key": "A-1"}]}',
    ],
)
def test_parse_items_tolerates_fences_prose_and_wrappers(answer: str) -> None:
    assert parse_items(answer) == [{"key": "A-1"}]


def test_parse_items_result_key_and_errors() -> None:
    assert parse_items('{"rows": [{"a": 1}]}', "rows") == [{"a": 1}]
    assert parse_items("[]") == []
    for bad in ("no json here", '{"items": "nope"}', "[1, 2]"):
        with pytest.raises(ValueError):
            parse_items(bad)


# --- config ----------------------------------------------------------------------------------
def test_config_defaults_and_validation(tmp_path: Path) -> None:
    cfg = parse_config("work", CONFIG)
    assert (cfg.provider, cfg.max_parallel, cfg.base.shards[1]["query"]) == ("copilot", 2, "closed")
    assert cfg.enrich[0].merge_on == "key"
    for bad in (
        {**CONFIG, "prompt_file": "../evil.md"},
        {**CONFIG, "allow": ["shell:ls"]},
        {**CONFIG, "enrich": [{"prompt_file": "x.md"}]},
    ):
        with pytest.raises(JobConfigError):
            parse_config("work", bad)
    with pytest.raises(JobConfigError):
        parse_config("../x", CONFIG)


def test_job_names_skip_examples(tmp_path: Path) -> None:
    write_job(tmp_path, "one")
    (tmp_path / "two.example.json").write_text("{}")
    assert job_names(tmp_path) == ["one"]
    with pytest.raises(KeyError):
        load_config(tmp_path, "missing")


# --- view ------------------------------------------------------------------------------------
def view_of(items: list[dict[str, Any]], cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    status: dict[str, Any] = {"running": False, "error": ""}
    return build_view(
        parse_config("work", cfg or CONFIG),
        {"fetched_at": 1.0, "took_seconds": 2.0, "items": items},
        status,
    )


def test_view_derives_classifies_links_and_orders() -> None:
    v = view_of([
        item("AB-1", "Done", status_category="Done", updated="2025-03-01"),
        item("AB-2", "To Do", updated="2025-02-01"),
        item("AB-3", "In Progress", updated="2025-01-01"),
        item("AB-4", "To Do", updated="2025-04-01"),
    ])  # fmt: skip
    assert [i["key"] for i in v["items"]] == [
        "AB-3",
        "AB-4",
        "AB-2",
        "AB-1",
    ]  # doing, todo (newest first), done
    first = v["items"][0]
    assert (first["project"], first["group"]) == ("AB", "doing")
    assert first["url"] == "https://tracker.example.com/browse/AB-3"
    assert v["items"][-1]["group"] == "done" and v["items"][1]["group"] == "todo"  # default group
    assert v["columns"][0]["field"] == "key" and v["fetched_at"] == 1.0


def test_view_unknown_group_sorts_last_and_classify_is_case_insensitive() -> None:
    cfg = {
        **CONFIG,
        "rules": [{"group": "doing", "status": ["in progress"]}],
        "default_group": "mystery",
    }
    v = view_of([item("A-1", "IN PROGRESS"), item("A-2", "x")], cfg)
    assert [i["group"] for i in v["items"]] == ["doing", "mystery"]


def test_view_subgroups_hide_parents_drop_empty_and_climb_to_epic() -> None:
    v = view_of([
        item("E-1", "To Do", type="Epic", title="Big epic", updated="2025-01-05"),
        item("E-2", "To Do", type="Epic", title="Childless epic"),
        item("S-1", parent="E-1", parent_type="Epic", parent_title="Epic", updated="2025-02-01"),
        item("T-1", parent="S-1", parent_type="Story", parent_title="Story", updated="2025-03-01"),
        item("N-1"),
    ])  # fmt: skip
    keys = [i["key"] for i in v["items"]]
    assert "E-1" not in keys and "E-2" not in keys  # hide_self
    by_key = {i["key"]: i for i in v["items"]}
    assert by_key["S-1"]["subgroup"] == "E-1"
    assert by_key["T-1"]["subgroup"] == "E-1"  # child of a child resolves up to the epic
    assert by_key["N-1"]["subgroup"] == ""
    assert [s["id"] for s in v["subgroups"]] == ["E-1"]  # childless epic dropped
    assert v["subgroups"][0]["latest"] == "2025-03-01"


def test_view_survives_empty_cache() -> None:
    cfg = parse_config("work", CONFIG)
    v = build_view(cfg, None, {"running": False, "error": ""})
    assert v["items"] == [] and v["fetched_at"] is None


# --- merge -----------------------------------------------------------------------------------
def test_merge_rows() -> None:
    base = [{"key": "A", "x": 1}]
    assert merge_rows(base, [{"key": "A", "y": 2}, {"key": "B"}], "key") == [
        {"key": "A", "x": 1, "y": 2},
        {"key": "B"},
    ]
    enriched = merge_rows(
        [{"key": "A"}], [{"key": "A", "y": 2}, {"key": "Z", "y": 9}], "key", add_unmatched=False
    )
    assert enriched == [{"key": "A", "y": 2}]  # an enrich row for an unknown item is ignored


async def wait_task(runner: JobRunner, name: str = "work") -> None:
    task = runner.state(name).task
    assert task is not None
    await task


def cached_count(cache: JobCache) -> int:
    data = cache.read("work")
    assert data is not None
    return len(data["items"])


# --- runner ----------------------------------------------------------------------------------
class JobProvider(FakeProvider):
    id = "copilot"

    def __init__(self) -> None:
        super().__init__()
        self.runs: list[JobRun] = []
        self.active = self.peak = 0
        self.answers: dict[str, Any] = {}
        self.delay = 0.0

    async def run_once(self, job: JobRun) -> str:
        self.runs.append(job)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(self.delay)
            for marker, answer in self.answers.items():
                if marker in job.prompt:
                    if isinstance(answer, Exception):
                        raise answer
                    return answer if isinstance(answer, str) else json.dumps(answer)
            return "[]"
        finally:
            self.active -= 1


Env = tuple[JobRunner, JobProvider, JobCache, list[float]]


@pytest.fixture
def env(tmp_path: Path) -> Env:
    provider = JobProvider()
    provider.answers = {
        "open": [item("A-1"), item("A-2")],
        "closed": [item("A-3", "Done")],
        "Extra": [{"key": "A-1", "milestone": "M1"}],
    }
    now = [1000.0]
    cache = JobCache(tmp_path / "cache")
    runner = JobRunner(
        {"copilot": provider},
        write_job(tmp_path / "jobs"),
        cache,
        tmp_path / "jobdir",
        lambda: now[0],
    )
    return runner, provider, cache, now


async def test_refresh_shards_in_parallel_enrich_merge_and_cache(env: Env) -> None:
    runner, provider, cache, _ = env
    provider.delay = 0.05
    await runner.run_refresh("work")
    data = cache.read("work")
    assert data is not None
    assert [i["key"] for i in data["items"]] == ["A-1", "A-2", "A-3"]
    assert data["items"][0]["milestone"] == "M1"  # enrich merged by key
    assert provider.peak <= 2  # max_parallel
    base_runs = [r for r in provider.runs if "Fetch" in r.prompt]
    assert sorted(r.prompt for r in base_runs) == [
        "Fetch tracker.example.com: closed",
        "Fetch tracker.example.com: open",
    ]
    run = base_runs[0]
    assert (run.allow, run.model, run.cwd.endswith("jobdir")) == (
        ["mcp:tracker/tracker-*"],
        "cheap",
        True,
    )


async def test_criterion_6_failed_refresh_keeps_previous_data_and_retries_later(env: Env) -> None:
    runner, provider, cache, now = env
    await runner.run_refresh("work")
    before = cache.read("work")
    provider.answers["closed"] = RuntimeError("tracker down")
    assert runner.start_refresh("work")
    await wait_task(runner)
    assert cache.read("work") == before  # previous data kept
    state = runner.state("work")
    assert "RuntimeError" in state.error and state.retry_at == now[0] + RETRY_AFTER_FAILURE_S
    assert runner.next_auto_refresh("work", 30) == state.retry_at


async def test_bad_answer_and_timeout_fail_the_refresh_without_touching_the_cache(env: Env) -> None:
    runner, provider, cache, _ = env
    provider.answers["open"] = "I could not do that"
    with pytest.raises(ValueError):
        await runner.run_refresh("work")
    assert cache.read("work") is None
    provider.answers["open"] = [item("A-1")]
    provider.delay = 6  # longer than timeout_seconds=5
    with pytest.raises(TimeoutError):
        await runner.run_refresh("work")


async def test_failed_enrich_still_caches_base(env: Env) -> None:
    runner, provider, cache, _ = env
    provider.answers["Extra"] = "garbage"
    await runner.run_refresh("work")
    data = cache.read("work")
    assert data is not None and len(data["items"]) == 3 and "milestone" not in data["items"][0]


async def test_refresh_returning_far_fewer_items_is_refused(env: Env) -> None:
    runner, provider, cache, _ = env
    provider.answers["open"] = [item(f"B-{n}") for n in range(20)]
    await runner.run_refresh("work")
    assert cached_count(cache) == 21
    provider.answers["open"] = [item("B-0")]
    with pytest.raises(RuntimeError, match="refused"):
        await runner.run_refresh("work")
    assert cached_count(cache) == 21


async def test_single_flight(env: Env) -> None:
    runner, provider, _, _ = env
    provider.delay = 0.1
    assert runner.start_refresh("work") is True
    assert runner.start_refresh("work") is False  # already running
    assert runner.state("work").running_since is not None
    await wait_task(runner)
    assert runner.state("work").running_since is None
    assert runner.start_refresh("work") is True
    await wait_task(runner)


async def test_tick_starts_due_jobs_only(env: Env) -> None:
    runner, _, cache, now = env
    assert runner.tick() == ["work"]  # never fetched
    await wait_task(runner)
    assert runner.tick() == []  # fresh
    now[0] += 31 * 60
    assert runner.tick() == ["work"]  # past refresh_minutes
    await wait_task(runner)


async def test_missing_provider_is_a_recorded_failure(tmp_path: Path) -> None:
    runner = JobRunner({}, write_job(tmp_path / "jobs"), JobCache(tmp_path / "c"), tmp_path / "j")
    runner.start_refresh("work")
    await wait_task(runner)
    assert "not available" in runner.state("work").error


async def test_a_blocked_agent_saying_no_items_does_not_wipe_the_cache(env: Env) -> None:
    runner, provider, cache, _ = env
    await runner.run_refresh("work")
    before = cache.read("work")

    async def blocked(job: JobRun) -> str:
        job.refused.add("tracker/other-tool")
        return "[]"

    provider.run_once = blocked  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="refused tools"):
        await runner.run_refresh("work")
    assert cache.read("work") == before
    assert runner.state("work").refused == ["tracker/other-tool"]
