"""Routes to list an MCP server's tools and to save the chosen ones into a job."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.jobs import setup as job_setup
from app.jobs.config import JobConfig, JobConfigError, load_config, parse_config
from app.jobs.runner import JobRunner
from app.jobs.servers import ServerChoiceError, detected_servers, resolve_allow
from app.jobs.tools import check_tool_names, describe, job_server, new_allow
from app.mcp_tools import McpToolLister, McpToolsError


class ServerBody(BaseModel):
    provider: str
    server: str


class AllowBody(BaseModel):
    tools: list[str]


def add_job_tool_routes(router: APIRouter, runner: JobRunner) -> None:
    async def listed(provider: str, server: str, allow: list[str]) -> list[dict[str, Any]]:
        lister = runner.providers.get(provider)
        if not isinstance(lister, McpToolLister):
            raise HTTPException(404, f"provider cannot list tools: {provider}")
        runner.jobs_dir.mkdir(parents=True, exist_ok=True)
        try:
            tools = await lister.list_mcp_tools(server, str(runner.jobs_dir))
        except McpToolsError as exc:
            raise HTTPException(502, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - runtime errors may carry secrets: type only
            raise HTTPException(502, f"Could not list tools: {type(exc).__name__}") from exc
        return describe(tools, server, allow)

    def job(name: str) -> tuple[JobConfig, str, str]:
        try:
            cfg = load_config(runner.config_dir, name)
            return (cfg, *job_server(cfg, runner.providers))
        except KeyError as exc:
            raise HTTPException(404, "unknown job") from exc
        except (JobConfigError, ServerChoiceError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.post("/jobs/tools")
    async def server_tools(body: ServerBody) -> dict[str, Any]:
        """For setup: only a server that was detected can be asked (it gets started)."""
        servers = detected_servers(runner.providers)
        if not any(s.provider == body.provider and s.name == body.server for s in servers):
            raise HTTPException(400, f"{body.provider} has no MCP server named {body.server!r}")
        return {"server": body.server, "tools": await listed(body.provider, body.server, [])}

    @router.post("/jobs/{name}/tools")
    async def job_tools(name: str) -> dict[str, Any]:
        cfg, server, _ = job(name)
        allow = resolve_allow(cfg, runner.providers)
        return {"server": server, "tools": await listed(cfg.provider, server, allow)}

    @router.put("/jobs/{name}/allow")
    def save_allow(name: str, body: AllowBody) -> dict[str, str]:
        cfg, server, token = job(name)
        try:
            check_tool_names(body.tools)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        config = {**cfg.raw, "allow": new_allow(cfg.allow, server, token, body.tools)}
        parse_config(name, config)
        path = runner.config_dir / f"{name}.json"
        job_setup.backup_config(path)
        job_setup.write_config(path, config)
        return {"name": name}
