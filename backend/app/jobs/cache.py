"""``data/cache/<job>.json`` = ``{fetched_at, took_seconds, items}``, written atomically."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


class JobCache:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def read(self, name: str) -> dict[str, Any] | None:
        try:
            data = json.loads((self._folder / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) and isinstance(data.get("items"), list) else None

    def delete(self, name: str) -> None:
        (self._folder / f"{name}.json").unlink(missing_ok=True)

    def write(
        self, name: str, fetched_at: float, took_seconds: float, items: list[dict[str, Any]]
    ) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        target = self._folder / f"{name}.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"fetched_at": fetched_at, "took_seconds": took_seconds, "items": items}),
            encoding="utf-8",
        )
        os.replace(tmp, target)  # a reader never sees a half-written cache
