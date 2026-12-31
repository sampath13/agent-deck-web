"""Which of a server's tools a read-only job should get, and writing that choice into its file."""

from __future__ import annotations

import re
from typing import Any

from app.jobs.allow import copilot_tool_allowed
from app.jobs.config import JobConfig
from app.jobs.servers import PLACEHOLDER, SERVER_NAME_RE, ServerChoiceError, resolve_server
from app.mcp_tools import McpTool
from app.providers.base import SessionProvider

# No ``*?[]``: each name is written into the allow list and must match only itself.
TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
READ_PREFIXES = ("get", "search", "fetch", "lookup", "list")


def _short(server: str, name: str) -> str:
    return name.removeprefix(f"{server}-")


def describe(tools: list[McpTool], server: str, allow: list[str]) -> list[dict[str, Any]]:
    """One row per tool: is it recognised as read-only, and may the job use it today?

    The server's own marking decides when it marks anything; otherwise the name does.
    """
    marked = any(t.read_only is not None for t in tools)
    rows = []
    for tool in tools:
        if not TOOL_NAME_RE.match(tool.name):
            continue
        short = _short(server, tool.name)
        looks = tool.read_only is True if marked else short.lower().startswith(READ_PREFIXES)
        rows.append(
            {
                "name": short,
                "description": tool.description[:200],
                "read_only": looks and tool.destructive is not True,
                "allowed": copilot_tool_allowed(allow, server, short)
                or copilot_tool_allowed(allow, server, f"{server}-{short}"),
            }
        )
    return sorted(rows, key=lambda r: (not r["read_only"], r["name"]))


def job_server(cfg: JobConfig, providers: dict[str, SessionProvider]) -> tuple[str, str]:
    """``(server name, how the file refers to it)`` for an existing job."""
    if any(PLACEHOLDER in entry for entry in cfg.allow):
        return resolve_server(cfg, providers), PLACEHOLDER
    names = {entry.removeprefix("mcp:").split("/", 1)[0] for entry in cfg.allow}
    if len(names) == 1 and SERVER_NAME_RE.match(name := names.pop()):
        return name, name
    raise ServerChoiceError(
        f"config/jobs/{cfg.name}.json does not name exactly one server: edit it by hand."
    )


def check_tool_names(tools: list[str]) -> None:
    if not tools:
        raise ValueError("Tick at least one tool.")
    if bad := [t for t in tools if not TOOL_NAME_RE.match(t)]:
        raise ValueError(f"Not a tool name: {bad[0]!r}")


def new_allow(old: list[str], server: str, token: str, tools: list[str]) -> list[str]:
    """Replace this server's entries with the chosen tools; other servers' entries stay."""
    mine = (f"mcp:{token}/", f"mcp:{server}/")
    kept = [entry for entry in old if not entry.startswith(mine)]
    return kept + [f"mcp:{token}/{tool}" for tool in tools]
