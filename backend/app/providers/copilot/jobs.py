"""Run a read-only job agent with the Copilot SDK (spec section 6).

The permission handler approves only MCP tools on the allow list and rejects everything else
(shell, file reads and writes, URLs...). The throwaway session is deleted afterwards.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Callable
from typing import Any

from app.jobs.allow import copilot_tool_allowed
from app.models import JobRun

from .control import CopilotRuntime

log = logging.getLogger(__name__)


def make_job_handler(allow: list[str], refused: set[str]) -> Callable[[Any, Any], Any]:
    async def on_request(request: Any, invocation: Any) -> Any:
        from copilot import rpc

        try:
            kind = str(
                getattr(getattr(request, "kind", None), "value", getattr(request, "kind", ""))
            )
            if kind == "mcp":
                server, tool = str(request.server_name), str(request.tool_name)
                if copilot_tool_allowed(allow, server, tool):
                    return rpc.PermissionDecisionApproveOnce()
                refused.add(f"{server}/{tool}")
        except Exception:  # noqa: BLE001 - fail closed
            log.exception("job permission check failed; rejecting")
        return rpc.PermissionDecisionReject(feedback="Not on this job's allow list")

    return on_request


async def run_job(runtime: CopilotRuntime, job: JobRun) -> str:
    client = await runtime.client()
    sid = str(uuid.uuid4())
    kwargs: dict[str, Any] = {
        "session_id": sid,
        "name": f"[job] {job.name}",
        "working_directory": job.cwd,
        "permissions": {"on_request": make_job_handler(job.allow, job.refused), "mode": "manual"},
        "enable_config_discovery": True,  # the user's signed-in MCP servers load
    }
    if job.model:
        kwargs["model"] = job.model
    if job.effort:
        kwargs["inference"] = {"reasoning_effort": job.effort}
    session = await client.create_session(**kwargs)
    idle, last = asyncio.Event(), {"text": ""}

    def on_event(event: Any) -> None:
        data = getattr(event, "data", None)
        name = type(data).__name__
        if name == "AssistantMessageData" and not getattr(event, "agent_id", None):
            content = getattr(data, "content", "")
            if isinstance(content, str) and content.strip():
                last["text"] = content
        elif name == "SessionIdleData":
            idle.set()

    session.on(on_event)
    try:
        await session.send(job.prompt)
        await idle.wait()
    finally:
        with contextlib.suppress(Exception):
            await session.disconnect()
        with contextlib.suppress(Exception):
            await client.delete_session(sid)
    return last["text"]
