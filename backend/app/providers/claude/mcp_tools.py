"""List an MCP server's tools through a throwaway Claude Code client. No prompt is sent."""

from __future__ import annotations

from typing import Any

from app.mcp_tools import McpTool, wait_connected
from app.models import JobRun

from .control import ClientFactory
from .jobs import build_job_options


async def list_tools(
    server: str, cwd: str, factory: ClientFactory, env: dict[str, str], cli_path: str | None
) -> list[McpTool]:
    # The job's own locked-down options with an empty allow list: nothing could run.
    options = build_job_options(JobRun("list-tools", "", "", cwd), env, cli_path)
    client = factory(options)
    await client.connect()
    found: dict[str, dict[str, Any]] = {}

    async def statuses() -> dict[str, tuple[str, str]]:
        response = await client.get_mcp_status()
        found.update({s["name"]: s for s in response["mcpServers"]})
        return {n: (s["status"], s.get("error", "")) for n, s in found.items()}

    try:
        await wait_connected(server, statuses)
        return [_tool(t) for t in found[server].get("tools", [])]
    finally:
        await client.disconnect()


def _tool(tool: dict[str, Any]) -> McpTool:
    hints = tool.get("annotations") or {}
    return McpTool(
        name=tool["name"],
        description=tool.get("description", ""),
        read_only=hints.get("readOnly"),
        destructive=hints.get("destructive"),
    )
