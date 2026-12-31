from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.providers.copilot.store import CopilotStore
from tests.conftest import SID_EVENTS, SID_TURNS


def test_sessions_listed_with_normalised_timestamps(copilot_home: Path) -> None:
    rows = {r["id"]: r for r in CopilotStore(copilot_home).sessions()}
    assert set(rows) == {SID_EVENTS, SID_TURNS}
    assert rows[SID_EVENTS]["created_at"] == "2025-01-02T03:04:05Z"
    assert rows[SID_EVENTS]["updated_at"] == "2025-01-02T04:00:00Z"
    assert rows[SID_TURNS]["updated_at"] == "2025-02-01T01:00:00Z"


def test_extras(copilot_home: Path) -> None:
    store = CopilotStore(copilot_home)
    assert store.files(SID_EVENTS)[0]["file_path"] == "src/demo.py"
    assert store.session("nope") is None


def test_database_is_opened_read_only(copilot_home: Path) -> None:
    store = CopilotStore(copilot_home)
    with store._connect() as conn:
        assert conn is not None
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM sessions")


def test_missing_database_and_tables_are_tolerated(tmp_path: Path) -> None:
    assert CopilotStore(tmp_path / "nothing-here").sessions() == []
    home = tmp_path / "bare"
    home.mkdir()
    sqlite3.connect(home / "session-store.db").close()  # empty database, no tables
    store = CopilotStore(home)
    assert store.sessions() == []
    assert store.turns("x") == []
