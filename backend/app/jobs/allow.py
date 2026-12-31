"""The job allow list: ``mcp:<server>/<tool>`` patterns (fnmatch). Everything else is refused."""

from __future__ import annotations

import fnmatch


def mcp_allowed(allow: list[str], server: str, tool: str) -> bool:
    target = f"mcp:{server}/{tool}"
    return any(fnmatch.fnmatchcase(target, pattern) for pattern in allow)


def copilot_tool_allowed(allow: list[str], server: str, tool: str) -> bool:
    """Copilot may report a tool as ``<server>-<tool>``, so ``get*`` must match it either way.

    Only this server's own name is stripped, so nothing from another server is let in.
    """
    short = tool.removeprefix(f"{server}-")
    return mcp_allowed(allow, server, tool) or mcp_allowed(allow, server, short)


def claude_tool_allowed(allow: list[str], tool_name: str) -> bool:
    """Claude names MCP tools ``mcp__<server>__<tool>``; anything else is refused."""
    if not tool_name.startswith("mcp__"):
        return False
    server, sep, tool = tool_name[len("mcp__") :].partition("__")
    return bool(sep) and mcp_allowed(allow, server, tool)
