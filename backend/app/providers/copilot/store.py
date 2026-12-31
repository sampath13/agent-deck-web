"""Read-only access to ``<home>/session-store.db``.

The file belongs to the Copilot CLI, so it is opened with ``mode=ro``: any write attempt raises
``sqlite3.OperationalError``. C# note: ``with closing(...)`` is Python's ``using`` block.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .timeutil import normalize_ts


class CopilotStore:
    def __init__(self, home: Path) -> None:
        self._path = home / "session-store.db"

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection | None]:
        if not self._path.is_file():
            yield None
            return
        uri = f"file:{quote(str(self._path))}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def _rows(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        """Run a query; a missing file, table or column yields an empty list (tolerant read)."""
        with self._connect() as conn:
            if conn is None:
                return []
            try:
                return [dict(r) for r in conn.execute(sql, params).fetchall()]
            except sqlite3.OperationalError:
                return []

    def sessions(self) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT id, cwd, repository, branch, summary, created_at, updated_at FROM sessions"
        )
        for row in rows:
            row["created_at"] = normalize_ts(row.get("created_at"))
            row["updated_at"] = normalize_ts(row.get("updated_at"))
        return rows

    def session(self, sid: str) -> dict[str, Any] | None:
        return next((r for r in self.sessions() if r["id"] == sid), None)

    def turns(self, sid: str) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM turns WHERE session_id = ? ORDER BY turn_index", (sid,))

    def checkpoints(self, sid: str) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM checkpoints WHERE session_id = ?", (sid,))

    def files(self, sid: str) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM session_files WHERE session_id = ?", (sid,))

    def refs(self, sid: str) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM session_refs WHERE session_id = ?", (sid,))
