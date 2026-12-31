"""Find the MCP servers a provider has configured, so a job can use one without hand-editing files.

Claude Code keeps user and per-project servers in ``~/.claude.json`` (next to, not inside,
``~/.claude``); the Copilot CLI keeps them in ``mcp-config.json`` inside its folder. Only names and
kinds are read: commands, URLs and any tokens in them are never returned. Connectors that live in a
person's online account (for example Claude's own Atlassian connector) are not in these files and
cannot be detected here.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

KNOWN_TRACKERS = ("atlassian", "jira", "confluence")


@dataclass(frozen=True, slots=True)
class McpServer:
    provider: str
    name: str
    kind: str  # "url" (remote) or "command" (local process)
    atlassian: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "name": self.name,
            "kind": self.kind,
            "atlassian": self.atlassian,
        }


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _from_block(provider: str, block: Any) -> list[McpServer]:
    if not isinstance(block, dict):
        return []
    found = []
    for name, spec in block.items():
        if not isinstance(name, str) or not isinstance(spec, dict):
            continue
        kind = "url" if spec.get("url") or spec.get("type") in ("http", "sse") else "command"
        # Judge by the server's name and, for remote servers, its host: never expose the value.
        host_hint = str(spec.get("url", "")).lower()
        is_atlassian = any(k in name.lower() or k in host_hint for k in KNOWN_TRACKERS)
        found.append(McpServer(provider, name, kind, is_atlassian))
    return found


def claude_servers(home: Path) -> list[McpServer]:
    """User-level and per-project servers from ``.claude.json``."""
    data: dict[str, Any] = {}
    for candidate in (
        home.parent / ".claude.json",
        home / ".claude.json",
    ):  # default, then CLAUDE_CONFIG_DIR
        data = _read_json(candidate)
        if data:
            break
    servers = _from_block("claude", data.get("mcpServers"))
    projects = data.get("projects")
    if isinstance(projects, dict):
        for project in projects.values():
            if isinstance(project, dict):
                servers += _from_block("claude", project.get("mcpServers"))
    return _unique(servers)


def copilot_servers(home: Path) -> list[McpServer]:
    return _unique(_from_block("copilot", _read_json(home / "mcp-config.json").get("mcpServers")))


def _unique(servers: list[McpServer]) -> list[McpServer]:
    seen: dict[tuple[str, str], McpServer] = {}
    for s in servers:
        seen.setdefault((s.provider, s.name), s)
    return list(seen.values())


_DETECTORS = {"claude": claude_servers, "copilot": copilot_servers}


def detect_all(homes: dict[str, Path]) -> list[McpServer]:
    """Servers for every provider that has a home folder, Atlassian ones first."""
    found: list[McpServer] = []
    for provider, home in homes.items():
        detector = _DETECTORS.get(provider)
        if detector is not None:
            found += detector(home)
    return sorted(found, key=lambda s: (not s.atlassian, s.provider, s.name))
