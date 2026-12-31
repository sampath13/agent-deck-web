"""Build the enabled providers from ``config/providers.json``.

A provider that fails to start (or is not installed) is reported and skipped (spec 2A.2, criterion
11): the other provider keeps working. Each entry may set ``"home"`` to point at a different
Copilot or Claude folder.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.providers.base import SessionProvider
from app.providers.claude import ClaudeProvider
from app.providers.claude.provider import default_home as claude_home
from app.providers.copilot import CopilotProvider
from app.providers.copilot.provider import default_home as copilot_home


class ProviderUnavailable(Exception):
    """The provider's data folder does not exist: the CLI was never installed or run."""


def _home(entry: dict[str, Any], default: Callable[[], Path]) -> Path:
    home = Path(entry["home"]).expanduser() if entry.get("home") else default()
    if not home.is_dir():
        raise ProviderUnavailable("not installed")
    return home


def _copilot(entry: dict[str, Any]) -> SessionProvider:
    return CopilotProvider(_home(entry, copilot_home))


def _claude(entry: dict[str, Any]) -> SessionProvider:
    return ClaudeProvider(_home(entry, claude_home))


FACTORIES: dict[str, Callable[[dict[str, Any]], SessionProvider]] = {
    "copilot": _copilot,
    "claude": _claude,
}


def load_providers(
    config_path: Path,
) -> tuple[dict[str, SessionProvider], dict[str, str]]:
    """Return (started providers, {name: reason} for every one skipped)."""
    started: dict[str, SessionProvider] = {}
    skipped: dict[str, str] = {}
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        entries = config["providers"]
    except (OSError, ValueError, KeyError):
        return started, {"config": f"cannot read {config_path.name}"}
    for name, entry in entries.items():
        if not isinstance(entry, dict) or not entry.get("enabled", False):
            skipped[name] = "disabled"
        elif name not in FACTORIES:
            skipped[name] = "not implemented yet"
        else:
            try:
                started[name] = FACTORIES[name](entry)
            except ProviderUnavailable as exc:
                skipped[name] = str(exc)
            except Exception as exc:  # noqa: BLE001 - one bad provider must not stop the app
                skipped[name] = f"failed to start: {type(exc).__name__}"
    return started, skipped
