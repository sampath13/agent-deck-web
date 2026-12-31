"""Ask a running agent runtime which tools an MCP server has. Shared by both providers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

CONNECT_TIMEOUT_S = 60.0
POLL_S = 0.5


@dataclass(frozen=True, slots=True)
class McpTool:
    name: str
    description: str = ""
    read_only: bool | None = None  # what the server claims; None = it says nothing
    destructive: bool | None = None


class McpToolsError(RuntimeError):
    """The tools could not be listed; the message says what the person can do."""


@runtime_checkable
class McpToolLister(Protocol):
    async def list_mcp_tools(self, server: str, cwd: str) -> list[McpTool]: ...


async def wait_connected(
    server: str,
    statuses: Callable[[], Awaitable[dict[str, tuple[str, str]]]],
    timeout: float = CONNECT_TIMEOUT_S,
) -> None:
    """Wait until ``server`` is connected. ``statuses`` gives ``{name: (status, error)}``."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        status, error = (await statuses()).get(server, ("missing", ""))
        if status == "connected":
            return
        if status == "needs-auth":
            raise McpToolsError(f"{server} needs sign-in: run /mcp auth in the CLI, then retry.")
        if status not in ("pending", "missing") or loop.time() >= deadline:
            raise McpToolsError(f"{server} is not connected ({status}). {error}".strip()[:300])
        await asyncio.sleep(POLL_S)
