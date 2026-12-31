"""Pin storage: ``data/pins.json`` as ``{"<provider>:<id>": epoch_seconds}``."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path


class Pins:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()  # C# ``lock`` statement

    def _load(self) -> dict[str, float]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        pins: dict[str, float] = {}
        for key, stamp in raw.items():
            if isinstance(key, str) and isinstance(stamp, int | float):
                # Older pins used a bare id and were all Copilot's.
                pins[key if ":" in key else f"copilot:{key}"] = float(stamp)
        return pins

    def _save(self, pins: dict[str, float]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(pins, indent=1), encoding="utf-8")
        os.replace(tmp, self._path)  # atomic: readers never see a half-written file

    def all(self) -> set[str]:
        with self._lock:
            return set(self._load())

    def set(self, provider: str, sid: str, pinned: bool) -> None:
        key = f"{provider}:{sid}"
        with self._lock:
            pins = self._load()
            if pinned:
                pins.setdefault(key, time.time())
            else:
                pins.pop(key, None)
            self._save(pins)
