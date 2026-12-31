"""``/api/control/jobs/{name}``: the job results screen's data and refresh button."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.jobs import setup as job_setup
from app.jobs.config import JOB_NAME_RE, JobConfig, JobConfigError, job_names, load_config
from app.jobs.runner import JobRunner
from app.jobs.servers import detected_servers, only_atlassian
from app.jobs.tools import check_tool_names
from app.jobs.view import build_view, runner_status
from app.jobs_tools_api import add_job_tool_routes


class SetupBody(BaseModel):
    provider: str
    server: str
    model: str = ""
    site: str = ""
    effort: str = ""
    tools: list[str] | None = None  # exact tool names; None = the read-only name patterns


def add_job_routes(router: APIRouter, runner: JobRunner) -> None:
    add_job_tool_routes(router, runner)

    def view(name: str) -> tuple[JobConfig, dict[str, Any]]:
        if not JOB_NAME_RE.match(name):
            raise HTTPException(400, "invalid job name")
        try:
            cfg = load_config(runner.config_dir, name)
        except KeyError as exc:
            raise HTTPException(404, "unknown job") from exc
        except JobConfigError as exc:
            raise HTTPException(500, str(exc)) from exc
        state = runner.state(name)
        status = runner_status(
            state.running_since,
            state.error,
            runner.next_auto_refresh(name, cfg.refresh_minutes),
            state.refused,
        )
        return cfg, build_view(cfg, runner.cache.read(name), status)

    # These two must come before ``/jobs/{name}``: "setup" would otherwise be read as a job name.
    @router.get("/jobs/setup")
    def setup_info() -> dict[str, Any]:
        """The MCP servers found for each provider, so the screen can offer a one-form setup."""
        servers = detected_servers(runner.providers)
        return {
            "servers": [s.as_dict() for s in servers],
            "has_job": bool(job_names(runner.config_dir)),
            "suggested": next((s.as_dict() for s in servers if s.atlassian), None),
        }

    @router.post("/jobs/setup")
    def create_job(body: SetupBody) -> dict[str, str]:
        if body.provider not in runner.providers:
            raise HTTPException(404, f"provider not available: {body.provider}")
        servers = detected_servers(runner.providers)
        if not any(s.provider == body.provider and s.name == body.server for s in servers):
            raise HTTPException(400, f"{body.provider} has no MCP server named {body.server!r}")
        target = runner.config_dir / f"{job_setup.JOB_NAME}.json"
        if target.exists():
            raise HTTPException(409, "A work-items job already exists. Edit its file instead.")
        try:
            if body.tools is not None:
                check_tool_names(body.tools)
            config, prompt = job_setup.build_job(
                body.provider,
                body.server,
                body.model,
                body.site,
                body.effort,
                # Leave the name out when it can be worked out, so the file is portable.
                pin=only_atlassian(servers, body.provider) != body.server,
                tools=body.tools,
            )
        except ValueError as exc:  # SetupError is one
            raise HTTPException(400, str(exc)) from exc
        runner.config_dir.mkdir(parents=True, exist_ok=True)
        # Prompt first: a config without its prompt would be a job that cannot run.
        (runner.config_dir / config["prompt_file"]).write_text(prompt, encoding="utf-8")
        job_setup.write_config(target, config)
        return {"name": job_setup.JOB_NAME}

    @router.get("/jobs")
    def list_jobs() -> dict[str, Any]:
        """Every configured job, so the screen can pick one (or explain that there are none).

        A job whose config is broken is still listed, with the reason, so it is not mistaken for
        a missing one.
        """
        jobs: list[dict[str, str]] = []
        for name in job_names(runner.config_dir):
            try:
                jobs.append(
                    {
                        "name": name,
                        "title": load_config(runner.config_dir, name).raw.get("title", name),
                        "problem": "",
                    }
                )
            except (JobConfigError, KeyError) as exc:
                jobs.append({"name": name, "title": name, "problem": str(exc)})
        return {"jobs": jobs, "config_dir": "config/jobs"}

    # Works on a broken config too: that is when a reset is needed most.
    @router.delete("/jobs/{name}")
    async def reset_job(name: str) -> dict[str, str]:
        if not JOB_NAME_RE.match(name):
            raise HTTPException(400, "invalid job name")
        if name not in job_names(runner.config_dir):
            raise HTTPException(404, "unknown job")
        job_setup.retire_job(runner.config_dir, name)  # first, so the scheduler cannot restart it
        await runner.forget(name)
        return {"name": name}

    @router.get("/jobs/{name}")
    def get_job(name: str) -> dict[str, Any]:
        return view(name)[1]

    # ``async def`` matters here: the route starts an asyncio task, so it must run on the event
    # loop. A plain ``def`` route is run in a worker thread that has no loop.
    @router.post("/jobs/{name}/refresh")
    async def refresh_job(name: str) -> dict[str, Any]:
        view(name)  # validates the name and config first
        started = runner.start_refresh(name)
        return {**view(name)[1], "started": started}
