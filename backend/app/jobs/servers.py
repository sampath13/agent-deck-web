"""Which MCP server a job means, so one job file works on machines that name the server differently.

An allow entry may say ``mcp:{{server}}/get*``. The name is the config's ``server`` value, or else
the only Atlassian server configured for the job's provider. With none, or several, the refresh
stops: an allow list is never filled in by guessing.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.catalog_homes import CatalogHomeAware
from app.jobs.config import JobConfig
from app.mcp_detect import McpServer, detect_all
from app.providers.base import SessionProvider

PLACEHOLDER = "{{server}}"
# No ``*?[]/``: a name is put into a pattern, and must not be able to widen it.
SERVER_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


class ServerChoiceError(RuntimeError):
    """The server cannot be decided; the message says what to do."""


def detected_servers(providers: dict[str, SessionProvider]) -> list[McpServer]:
    homes: dict[str, Path] = {
        n: p.home for n, p in providers.items() if isinstance(p, CatalogHomeAware)
    }
    return detect_all(homes)


def only_atlassian(servers: list[McpServer], provider: str) -> str | None:
    names = [s.name for s in servers if s.provider == provider and s.atlassian]
    return names[0] if len(names) == 1 else None


def resolve_server(cfg: JobConfig, providers: dict[str, SessionProvider]) -> str:
    """The config's ``server``, else the only Atlassian server of the job's provider."""
    name = str(cfg.raw.get("server", ""))
    if not name:
        servers = detected_servers(providers)
        found = only_atlassian(servers, cfg.provider)
        if found is None:
            names = ", ".join(s.name for s in servers if s.provider == cfg.provider) or "none"
            raise ServerChoiceError(
                f'Cannot tell which MCP server to use: add "server": "<name>" to '
                f"config/jobs/{cfg.name}.json. Servers found for {cfg.provider}: {names}"
            )
        name = found
    if not SERVER_NAME_RE.match(name):
        raise ServerChoiceError(f"The MCP server name {name!r} cannot be used in an allow list.")
    return name


def resolve_allow(cfg: JobConfig, providers: dict[str, SessionProvider]) -> list[str]:
    """The allow list with ``{{server}}`` filled in. Lists without it are returned unchanged."""
    if not any(PLACEHOLDER in entry for entry in cfg.allow):
        return cfg.allow
    name = resolve_server(cfg, providers)
    return [entry.replace(PLACEHOLDER, name) for entry in cfg.allow]
