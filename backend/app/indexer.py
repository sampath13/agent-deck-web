"""The app's own search index: ``data/index.db`` (SQLite FTS5), rebuildable from the providers.

``sessions`` holds list metadata; ``search`` is the full-text table. The ``Indexer`` asks each
provider only for sessions whose source changed (``scan(known)``) and drops deleted ones.

C# note: a new connection per operation (``with closing(...)``) is deliberate. Python's sqlite3
connections are tied to the creating thread by default, and the indexer runs in a worker thread
while requests run in FastAPI's threadpool; SQLite's WAL mode makes that safe.
"""

from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from app.models import SessionRecord, Thread
from app.providers.base import SessionProvider

log = logging.getLogger(__name__)

SEARCH_HIT_LIMIT = 2000
CONTENT_LIMIT = 200_000  # characters indexed per session
_TERM_RE = re.compile(r"[\w.\-]+")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    provider TEXT NOT NULL, id TEXT NOT NULL, cwd TEXT, repository TEXT, branch TEXT,
    title TEXT, created_at TEXT, updated_at TEXT, source_mtime INTEGER,
    PRIMARY KEY (provider, id)
);
CREATE VIRTUAL TABLE IF NOT EXISTS search
    USING fts5(provider UNINDEXED, id UNINDEXED, title, meta, content);
"""
# Bump when the tables change shape. The index is only a cache, so an old one is dropped and
# rebuilt.
SCHEMA_VERSION = 2


def fts_query(text: str) -> str:
    """Split on ``[\\w.\\-]+`` and double-quote every term; terms are ANDed. Quoting stops the
    user's text from being read as FTS operators (``OR``, ``NEAR``, ``*``, ``:``...)."""
    # The trailing * makes each term match the start of a word, so results appear while typing.
    # A term with no letter or digit (a lone "-") is dropped: it would hide every result.
    return " ".join(f'"{t}"*' for t in _TERM_RE.findall(text) if any(c.isalnum() for c in t))


def thread_text(thread: Thread) -> str:
    """Flatten a thread to searchable text: messages, reasoning, tool purposes (not results)."""
    parts: list[str] = []

    def add_nodes(nodes: list[Any]) -> None:
        for node in nodes:
            parts.extend([node.content, node.reasoning])
            for call in node.tool_calls:
                parts.extend([call.purpose, call.summary])
                add_nodes(call.nested)

    for turn in thread.turns:
        parts.append(turn.user)
        add_nodes(turn.nodes)
    return "\n".join(p for p in parts if p)[:CONTENT_LIMIT]


class SearchIndex:
    def __init__(self, db_path: Path) -> None:
        self.path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                # Both tables: an empty ``sessions`` table is what makes the indexer re-read
                # everything.
                conn.execute("DROP TABLE IF EXISTS sessions")
                conn.execute("DROP TABLE IF EXISTS search")
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=10)) as conn:
            conn.row_factory = sqlite3.Row
            with conn:  # commit on success, roll back on error
                yield conn

    def known(self, provider: str) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, source_mtime FROM sessions WHERE provider = ?", (provider,)
            )
            return {r["id"]: r["source_mtime"] for r in rows}

    def upsert(self, rec: SessionRecord, content: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",
                (rec.provider, rec.id, rec.cwd, rec.repository, rec.branch, rec.title,
                 rec.created_at, rec.updated_at, rec.source_mtime),
            )  # fmt: skip
            conn.execute("DELETE FROM search WHERE provider = ? AND id = ?", (rec.provider, rec.id))
            conn.execute(
                "INSERT INTO search VALUES (?,?,?,?,?)",
                (rec.provider, rec.id, rec.title, f"{rec.repository} {rec.branch}", content),
            )

    def remove(self, provider: str, ids: set[str]) -> None:
        with self._connect() as conn:
            for sid in ids:
                conn.execute("DELETE FROM sessions WHERE provider = ? AND id = ?", (provider, sid))
                conn.execute("DELETE FROM search WHERE provider = ? AND id = ?", (provider, sid))

    def sessions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM sessions")]

    def get(self, provider: str, sid: str) -> dict[str, Any] | None:
        """One session's metadata row (title, cwd, repository, branch, timestamps), or None."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE provider = ? AND id = ?", (provider, sid)
            ).fetchone()
            return dict(row) if row else None

    def has(self, provider: str, sid: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM sessions WHERE provider = ? AND id = ?", (provider, sid)
            ).fetchone()
            return row is not None

    def search(self, text: str) -> list[tuple[str, str, str]]:
        """Return ``(provider, id, snippet)`` for the best hits; ``[[ ]]`` mark the matches."""
        query = fts_query(text)
        if not query:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                # Column -1: the snippet comes from whichever column matched. A title hit outranks
                # a repository or branch hit, which outranks a mention in the conversation.
                "SELECT provider, id, snippet(search, -1, '[[', ']]', ' … ', 24) AS snip "
                "FROM search WHERE search MATCH ? ORDER BY bm25(search, 0, 0, 8, 4, 1) LIMIT ?",
                (query, SEARCH_HIT_LIMIT),
            )
            return [(r["provider"], r["id"], r["snip"]) for r in rows]


class Indexer:
    def __init__(self, index: SearchIndex, providers: dict[str, SessionProvider]) -> None:
        self.index = index
        self.providers = providers

    def run_once(self) -> int:
        """One pass over every provider. Returns how many sessions were (re)indexed."""
        changed = 0
        for name, provider in self.providers.items():
            try:
                known = self.index.known(name)
                for record in provider.scan(known):
                    try:
                        content = thread_text(provider.thread(record.id))
                    except Exception:  # noqa: BLE001 - one unreadable session must not stop the pass
                        log.exception("cannot read %s/%s", name, record.id)
                        content = ""
                    self.index.upsert(record, content)
                    changed += 1
                gone = set(known) - provider.session_ids()
                if gone:
                    self.index.remove(name, gone)
            except Exception:  # noqa: BLE001 - a failing provider is skipped, others still index
                log.exception("indexing %s failed", name)
        return changed

    async def loop(self, interval: float = 10.0) -> None:
        while True:
            await asyncio.to_thread(self.run_once)
            await asyncio.sleep(interval)
