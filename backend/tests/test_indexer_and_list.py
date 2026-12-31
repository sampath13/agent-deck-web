"""Milestone 2 acceptance: criteria 1 and 2 (list ranking, search with snippet), pins, filters."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.indexer import SearchIndex, fts_query
from app.main import create_app
from app.procutil import clear_own_pids_cache
from app.providers.copilot import CopilotProvider
from tests.conftest import SID_EVENTS, SID_TURNS, ev, write_events

HEADERS = {"X-Requested-With": "agent-ui"}


def build(home: Path, tmp_path: Path) -> TestClient:
    app = create_app(
        {"copilot": CopilotProvider(home)},
        frontend_dist=tmp_path / "no-dist",
        data_dir=tmp_path / "data",
        run_indexer=False,
    )
    app.state.indexer.run_once()
    return TestClient(app, base_url="http://127.0.0.1")


@pytest.fixture
def client(copilot_home: Path, tmp_path: Path) -> TestClient:
    return build(copilot_home, tmp_path)


def ids(client: TestClient, **params: object) -> list[str]:
    return [i["id"] for i in client.get("/api/sessions", params=params).json()["items"]]  # type: ignore[arg-type]


# --- index ---------------------------------------------------------------------------------
def test_fts_query_quotes_every_term_as_a_prefix() -> None:
    assert fts_query("git push") == '"git"* "push"*'
    assert fts_query('OR NEAR( "x" * a:b') == '"OR"* "NEAR"* "x"* "a"* "b"*'  # operators defused
    assert fts_query("fix - . bug") == '"fix"* "bug"*'  # punctuation-only terms are dropped
    assert fts_query("- ...") == ""
    assert fts_query("   ") == ""


def test_search_finds_past_prompt_with_highlighted_snippet(client: TestClient) -> None:
    body = client.get("/api/sessions", params={"q": "demo files"}).json()
    assert [i["id"] for i in body["items"]] == [SID_EVENTS]
    assert "[[demo]]" in body["items"][0]["snippet"] or "[[files]]" in body["items"][0]["snippet"]


def test_search_covers_title_repository_and_branch(client: TestClient) -> None:
    assert ids(client, q="store only") == [SID_TURNS]  # a title no message contains
    assert ids(client, q="demo/repo") == [SID_EVENTS]  # repository
    assert ids(client, q="dev") == [SID_TURNS]  # branch
    assert ids(client, q="sess hel") == [SID_EVENTS]  # one term from the title, one from the text
    body = client.get("/api/sessions", params={"q": "store"}).json()
    assert "[[Store]]" in body["items"][0]["snippet"]  # the snippet shows where it matched


def test_an_old_index_is_rebuilt_so_new_columns_are_filled(
    copilot_home: Path, tmp_path: Path
) -> None:
    import sqlite3

    path = tmp_path / "data" / "index.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as db:  # the previous shape, holding a row the indexer would skip
        db.execute("CREATE TABLE sessions (provider TEXT, id TEXT, source_mtime INTEGER)")
        db.execute(
            "CREATE VIRTUAL TABLE search USING fts5(provider UNINDEXED, id UNINDEXED, content)"
        )
    client = build(copilot_home, tmp_path)
    assert ids(client, q="store only") == [SID_TURNS]
    index = SearchIndex(path)  # reopening the current shape keeps the data
    assert index.has("copilot", SID_TURNS)


def test_search_matches_the_start_of_a_word_while_still_typing(client: TestClient) -> None:
    assert set(ids(client, q="hel")) == {SID_EVENTS, SID_TURNS}  # "helper" and "hello"
    assert ids(client, q="dem fil") == [SID_EVENTS]  # every partial term must match
    assert ids(client, q="help - ") == [SID_EVENTS]  # a stray dash hides nothing
    assert ids(client, q="elper") == []  # start of a word only, not the middle
    body = client.get("/api/sessions", params={"q": "dem"}).json()
    assert "[[demo]]" in body["items"][0]["snippet"].lower()  # the whole matched word


def test_search_covers_assistant_text_and_is_and_of_terms(client: TestClient) -> None:
    assert ids(client, q="helper") == [SID_EVENTS]  # text of a nested subagent message
    assert ids(client, q="demo nonexistentword") == []
    assert ids(client, q="hello") == [SID_TURNS]  # store-only session (turns fallback)
    assert ids(client, q="!!!") == []


def test_incremental_indexing_and_deletion(copilot_home: Path, tmp_path: Path) -> None:
    client = build(copilot_home, tmp_path)
    indexer = client.app.state.indexer  # type: ignore[attr-defined]
    assert indexer.run_once() == 0  # nothing changed
    path = copilot_home / "session-state" / SID_EVENTS / "events.jsonl"
    write_events(path, [ev("user.message", {"content": "completely new zebra topic"})])
    assert indexer.run_once() == 1
    assert ids(client, q="zebra") == [SID_EVENTS]
    assert ids(client, q="helper") == []  # old content replaced
    import shutil
    import sqlite3

    shutil.rmtree(copilot_home / "session-state" / SID_EVENTS)
    with sqlite3.connect(copilot_home / "session-store.db") as db:
        db.execute("DELETE FROM sessions WHERE id = ?", (SID_EVENTS,))
    indexer.run_once()
    assert SID_EVENTS not in ids(client)


def test_provider_failure_does_not_stop_indexing(tmp_path: Path, copilot_home: Path) -> None:
    class Broken(CopilotProvider):
        id = "broken"

        def scan(self, known):  # type: ignore[no-untyped-def]
            raise RuntimeError("boom")

    from app.indexer import Indexer

    index = SearchIndex(tmp_path / "i.db")
    Indexer(
        index, {"broken": Broken(copilot_home), "copilot": CopilotProvider(copilot_home)}
    ).run_once()
    assert index.has("copilot", SID_EVENTS)


# --- list ----------------------------------------------------------------------------------
def test_list_newest_first_with_fields(client: TestClient) -> None:
    body = client.get("/api/sessions").json()
    assert body["total"] == 2
    assert [i["id"] for i in body["items"]] == [SID_TURNS, SID_EVENTS]  # updated 2025-02 > 2025-01
    first = body["items"][0]
    assert first["provider"] == "copilot" and first["owner"] is None and first["pinned"] is False


def test_working_and_live_rank_first_and_foreign_holder_is_cli(
    copilot_home: Path, tmp_path: Path
) -> None:
    clear_own_pids_cache()
    (copilot_home / "session-state" / SID_EVENTS / "inuse.1.lock").write_text("")  # alive, foreign
    client = build(copilot_home, tmp_path)
    items = client.get("/api/sessions").json()["items"]
    assert items[0]["id"] == SID_EVENTS  # older, but live
    assert items[0]["live"] and items[0]["owner"] == "cli"


def test_filters_paging_and_dates(client: TestClient) -> None:
    assert ids(client, repository="demo/repo") == [SID_EVENTS]
    assert ids(client, branch="dev") == [SID_TURNS]
    assert ids(client, date_from="2025-02-01") == [SID_TURNS]
    assert ids(client, date_to="2025-01-31") == [SID_EVENTS]
    assert ids(client, limit=1, offset=1) == [SID_EVENTS]
    assert client.get("/api/sessions", params={"date_from": "yesterday"}).status_code == 400
    assert client.get("/api/sessions", params={"limit": 9999}).status_code == 422
    assert client.get("/api/filters").json() == {
        "repos": ["demo/other", "demo/repo"],
        "branches": ["dev", "main"],
    }


def test_job_sessions_are_hidden(copilot_home: Path, tmp_path: Path) -> None:
    import sqlite3

    jobs = tmp_path / "data" / "jobs" / "work-items"
    with sqlite3.connect(copilot_home / "session-store.db") as db:
        db.execute("UPDATE sessions SET cwd = ? WHERE id = ?", (str(jobs), SID_TURNS))
    assert ids(build(copilot_home, tmp_path)) == [SID_EVENTS]


def test_job_dir_check_is_not_a_wildcard(tmp_path: Path) -> None:
    from app.listing import is_job_session

    jobs = tmp_path / "data_x" / "jobs"
    assert is_job_session(str(jobs / "a"), jobs)
    assert not is_job_session(str(tmp_path / "dataXx" / "jobs" / "a"), jobs)
    assert not is_job_session(str(tmp_path / "data_x" / "jobs-other"), jobs)


# --- pins ----------------------------------------------------------------------------------
def test_pin_moves_session_to_top_and_persists(client: TestClient, tmp_path: Path) -> None:
    url = f"/api/control/sessions/copilot/{SID_EVENTS}/pin"
    assert client.post(url, json={"pinned": True}, headers=HEADERS).json() == {
        "id": SID_EVENTS,
        "pinned": True,
    }
    assert ids(client)[0] == SID_EVENTS
    assert (tmp_path / "data" / "pins.json").is_file()
    assert client.get(f"/api/sessions/copilot/{SID_EVENTS}").json()["pinned"] is True
    client.post(url, json={"pinned": False}, headers=HEADERS)
    assert ids(client)[0] == SID_TURNS


def test_legacy_pins_migrate_to_copilot_prefix(copilot_home: Path, tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "pins.json").write_text(f'{{"{SID_EVENTS}": 1700000000}}')
    assert ids(build(copilot_home, tmp_path))[0] == SID_EVENTS


def test_pin_guard_and_validation(client: TestClient) -> None:
    url = f"/api/control/sessions/copilot/{SID_EVENTS}/pin"
    assert client.post(url, json={"pinned": True}).status_code == 403  # no custom header
    bad_origin = {**HEADERS, "Origin": "https://evil.example"}
    assert client.post(url, json={"pinned": True}, headers=bad_origin).status_code == 403
    ok_origin = {**HEADERS, "Origin": "http://localhost:5173"}
    assert client.post(url, json={"pinned": True}, headers=ok_origin).status_code == 200
    assert (
        client.post(
            "/api/control/sessions/copilot/nope!/pin", json={"pinned": True}, headers=HEADERS
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/control/sessions/x/aaaaaaaa/pin", json={"pinned": True}, headers=HEADERS
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/control/sessions/copilot/eeeeeeee-0/pin", json={"pinned": True}, headers=HEADERS
        ).status_code
        == 404
    )


def test_control_routes_also_reject_foreign_host(client: TestClient) -> None:
    url = f"/api/control/sessions/copilot/{SID_EVENTS}/pin"
    r = client.post(url, json={"pinned": True}, headers={**HEADERS, "Host": "evil.example"})
    assert r.status_code == 400


# --- performance (spec 0.2: 2000 sessions in 1 s after warm-up) ------------------------------
def test_two_thousand_sessions_list_and_search_fast(tmp_path: Path) -> None:
    import sqlite3

    home = tmp_path / "big"
    home.mkdir()
    db = sqlite3.connect(home / "session-store.db")
    db.execute(
        "CREATE TABLE sessions (id TEXT, cwd TEXT, repository TEXT, branch TEXT, "
        "summary TEXT, created_at TEXT, updated_at TEXT)"
    )
    rows = [
        (
            f"{i:08x}-0000-4000-8000-000000000000",
            f"/w/{i % 20}",
            f"demo/r{i % 20}",
            "main",
            f"Session {i}",
            "2025-01-01 00:00:00",
            f"2025-01-01 {i % 24:02d}:{i % 60:02d}:00",
        )
        for i in range(2000)
    ]
    db.executemany("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)", rows)
    db.commit()
    db.close()
    for sid, *_ in rows[:2000:4]:  # a quarter have a (small) event log
        write_events(
            home / "session-state" / sid / "events.jsonl",
            [ev("user.message", {"content": f"needle{sid[:4]} haystack"})],
        )
    client = build(home, tmp_path)
    start = time.perf_counter()
    assert client.get("/api/sessions").json()["total"] == 2000
    assert client.get("/api/sessions", params={"q": "haystack"}).json()["total"] == 500
    assert time.perf_counter() - start < 1.0
