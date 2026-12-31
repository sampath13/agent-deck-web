from __future__ import annotations

from pathlib import Path

import pytest

from app.models import Capabilities
from app.providers.base import SessionProvider
from app.providers.copilot import CopilotProvider
from tests.conftest import SID_EVENTS, SID_TURNS


def test_satisfies_the_contract(copilot_home: Path) -> None:
    provider: SessionProvider = CopilotProvider(copilot_home)  # mypy checks this line
    assert isinstance(provider, SessionProvider)
    assert provider.id == "copilot"
    assert isinstance(provider.capabilities, Capabilities)


def test_scan_returns_records_and_skips_unchanged(copilot_home: Path) -> None:
    provider = CopilotProvider(copilot_home)
    records = {r.id: r for r in provider.scan({})}
    assert set(records) == {SID_EVENTS, SID_TURNS}
    first = records[SID_EVENTS]
    assert (first.provider, first.title, first.repository) == (
        "copilot",
        "Demo session",
        "demo/repo",
    )
    assert first.source_mtime > 0 and records[SID_TURNS].source_mtime > 0
    known = {r.id: r.source_mtime for r in records.values()}
    assert list(provider.scan(known)) == []


def test_new_live_session_not_in_store_appears_from_workspace_yaml(copilot_home: Path) -> None:
    sid = "cccccccc-0000-4000-8000-000000000003"
    folder = copilot_home / "session-state" / sid
    folder.mkdir()
    (folder / "workspace.yaml").write_text("cwd: /work/new\nsummary: Fresh one\nbranch: feat\n")
    (folder / "events.jsonl").write_text("")
    provider = CopilotProvider(copilot_home)
    assert sid in provider.session_ids()
    stub = next(r for r in provider.scan({}) if r.id == sid)
    assert (stub.title, stub.cwd, stub.branch) == ("Fresh one", "/work/new", "feat")


def test_broken_workspace_yaml_is_ignored(copilot_home: Path) -> None:
    sid = "dddddddd-0000-4000-8000-000000000004"
    folder = copilot_home / "session-state" / sid
    folder.mkdir()
    (folder / "workspace.yaml").write_text(": : [unclosed")
    (folder / "events.jsonl").write_text("")
    assert sid not in {r.id for r in CopilotProvider(copilot_home).scan({})}


def test_thread_from_events_and_fallback_to_turns(copilot_home: Path) -> None:
    provider = CopilotProvider(copilot_home)
    from_events = provider.thread(SID_EVENTS)
    assert from_events.source == "events"
    assert from_events.files[0]["file_path"] == "src/demo.py"
    from_turns = provider.thread(SID_TURNS)
    assert from_turns.source == "turns"
    assert from_turns.turns[0].user == "hello"
    assert from_turns.turns[0].nodes[0].content == "hi there"


def test_version_token(copilot_home: Path) -> None:
    provider = CopilotProvider(copilot_home)
    assert provider.version(SID_EVENTS).endswith("-I")
    assert provider.version(SID_TURNS) == "0-I"


def test_bad_session_id_never_reaches_the_filesystem(copilot_home: Path) -> None:
    provider = CopilotProvider(copilot_home)
    assert provider.status("../../etc").owner == "cli"  # fail closed
    with pytest.raises(ValueError):
        provider.thread("../../etc")
