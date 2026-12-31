"""Where the pickers read global skills, agents and prompts, per provider.

By default that is the provider's own data folder (``~/.copilot``, ``~/.claude``). A person can
point it somewhere else in Settings; the choice lives in ``data/settings.json`` (user data,
git-ignored). It only affects the pickers: sessions are still found through
``config/providers.json``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.folders import check_folder
from app.providers.base import SessionProvider


@runtime_checkable
class CatalogHomeAware(Protocol):
    """Implemented by providers whose pickers read from a folder that can be overridden."""

    home: Path

    def set_catalog_home(self, path: Path | None) -> None: ...

    def catalog_counts(self) -> dict[str, int]: ...


class CatalogHomes:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> dict[str, str]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))["catalog_homes"]
        except (OSError, ValueError, KeyError, TypeError):
            return {}
        return {
            k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str) and v.strip()
        }

    def save(self, values: dict[str, str]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"catalog_homes": values}, indent=1), encoding="utf-8")
        os.replace(tmp, self._path)  # atomic: a reader never sees half a file

    def apply(self, providers: dict[str, SessionProvider], values: dict[str, str]) -> None:
        """Point each provider's pickers at its configured folder (or back to its default)."""
        for name, provider in providers.items():
            if isinstance(provider, CatalogHomeAware):
                chosen = values.get(name, "").strip()
                provider.set_catalog_home(Path(check_folder(chosen).path) if chosen else None)
