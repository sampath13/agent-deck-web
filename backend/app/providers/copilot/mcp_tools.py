"""List an MCP server's tools through a throwaway Copilot session. No prompt is sent."""

from __future__ import annotations

import contextlib
import uuid
from typing import Any

from app.mcp_tools import McpTool, wait_connected

from .control import CopilotRuntime
from .jobs import make_job_handler


async def list_tools(runtime: CopilotRuntime, server: str, cwd: str) -> list[McpTool]:
    from copilot import rpc

    client = await runtime.client()
    sid = str(uuid.uuid4())
    session = await client.create_session(
        session_id=sid,
        working_directory=cwd,
        permissions={"on_request": make_job_handler([], set()), "mode": "manual"},  # refuses all
        enable_config_discovery=True,
    )

    async def statuses() -> dict[str, tuple[str, str]]:
        found = (await session.rpc.mcp.list()).servers
        return {s.name: (str(getattr(s.status, "value", s.status)), s.error or "") for s in found}

    try:
        await wait_connected(server, statuses)
        result = await session.rpc.mcp.list_tools(rpc.MCPListToolsRequest(server_name=server))
        return [_tool(t) for t in result.tools]
    finally:
        with contextlib.suppress(Exception):
            await session.disconnect()
        with contextlib.suppress(Exception):
            await client.delete_session(sid)


def _tool(tool: Any) -> McpTool:
    hints = tool.annotations
    return McpTool(
        name=tool.name,
        description=tool.description or "",
        read_only=getattr(hints, "read_only_hint", None),
        destructive=getattr(hints, "destructive_hint", None),
    )
