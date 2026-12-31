"""The job HTTP routes end to end (fake job provider, temp config and cache)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from app.main import create_app
from tests.test_jobs_core import JobProvider, item, write_job

H = {"X-Requested-With": "agent-ui"}


def make_app(tmp_path: Path) -> tuple[object, JobProvider]:
    provider = JobProvider()
    provider.answers = {
        "open": [item("A-1", "In Progress")],
        "closed": [item("A-2", "Done", status_category="Done")],
    }
    app = create_app(
        {"copilot": provider},
        frontend_dist=tmp_path / "none",
        data_dir=tmp_path / "data",
        run_indexer=False,
        ask_rules_path=tmp_path / "ask.json",
        job_config_dir=write_job(tmp_path / "jobs"),
    )
    return app, provider


async def test_job_view_refresh_and_single_flight(tmp_path: Path) -> None:
    app, provider = make_app(tmp_path)
    provider.delay = 0.1
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        empty = (await http.get("/api/control/jobs/work")).json()
        assert empty["items"] == [] and empty["fetched_at"] is None and empty["running"] is False
        first = (await http.post("/api/control/jobs/work/refresh")).json()
        assert first["started"] is True and first["running"] is True
        assert (await http.post("/api/control/jobs/work/refresh")).json()["started"] is False
        await app.state.jobs.state("work").task  # type: ignore[attr-defined]
        done = (await http.get("/api/control/jobs/work")).json()
        assert [i["key"] for i in done["items"]] == ["A-1", "A-2"]
        assert done["items"][0]["group"] == "doing" and done["items"][0]["url"].endswith("/A-1")
        assert done["running"] is False and done["error"] == "" and done["fetched_at"]
        assert done["columns"][0]["field"] == "key" and done["next_auto_refresh"]


async def test_failed_refresh_reports_error_and_keeps_data(tmp_path: Path) -> None:
    app, provider = make_app(tmp_path)
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        await http.post("/api/control/jobs/work/refresh")
        await app.state.jobs.state("work").task  # type: ignore[attr-defined]
        provider.answers["open"] = RuntimeError("tracker down")
        await http.post("/api/control/jobs/work/refresh")
        await app.state.jobs.state("work").task  # type: ignore[attr-defined]
        view = (await http.get("/api/control/jobs/work")).json()
        assert len(view["items"]) == 2  # previous data kept (acceptance criterion 6)
        assert "RuntimeError" in view["error"]
        assert view["next_auto_refresh"] > view["fetched_at"]


async def test_job_route_validation_and_guard(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        assert (await http.get("/api/control/jobs/nope", headers=H)).status_code == 404
        assert (await http.get("/api/control/jobs/bad name!", headers=H)).status_code in (400, 404)
        assert (
            await http.post("/api/control/jobs/work/refresh")
        ).status_code == 403  # no CSRF header
        bad_host = await http.get("/api/control/jobs/work", headers={**H, "Host": "evil.example"})
        assert bad_host.status_code == 400
    await asyncio.sleep(0)


async def test_job_list_names_real_jobs_not_examples_and_flags_broken_ones(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    folder = tmp_path / "jobs"
    (folder / "work-items.example.json").write_text("{}")  # documentation, not a job
    (folder / "broken.json").write_text("{ not json")
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        jobs = (await http.get("/api/control/jobs")).json()["jobs"]
    by_name = {j["name"]: j for j in jobs}
    assert set(by_name) == {"broken", "work"}  # "work" is the fixture's real job
    assert by_name["work"] == {"name": "work", "title": "Items", "problem": ""}
    assert by_name["broken"]["problem"]


async def test_job_list_is_empty_when_there_are_no_jobs(tmp_path: Path) -> None:
    app, _ = make_app(tmp_path)
    for f in (tmp_path / "jobs").glob("*.json"):
        f.unlink()
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        assert (await http.get("/api/control/jobs")).json()["jobs"] == []
