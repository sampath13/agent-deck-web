"""A session started from "+ New" must be visible at once, named, and never fail silently."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage
from fastapi.testclient import TestClient

from app.control import ControlManager
from app.errors import ControlError
from app.failure_text import MAX_LEN, describe_failure, redact, shorten
from app.main import create_app
from app.models import NewSession, SendOptions, SessionRecord
from app.perms import AskPolicy
from app.providers.claude.control import turn_error
from tests.fakes import FakeProvider

# --- failure text ----------------------------------------------------------------------------


def test_failure_text_keeps_the_detail_not_just_the_class_name() -> None:
    assert describe_failure(RuntimeError("cannot start: no such folder")) == (
        "RuntimeError: cannot start: no such folder"
    )
    assert describe_failure(ValueError()) == "ValueError"  # nothing more to say
    assert describe_failure(FileNotFoundError("claude not found")).startswith("FileNotFoundError")


def test_failure_text_hides_secrets_and_is_short_and_one_line() -> None:
    nasty = (
        "failed\nANTHROPIC_API_KEY=sk-ant-abcdefghijklmnop Authorization: Bearer abc.def-ghi12345 "
        "ghp_abcdefghijklmnopqrstu"
    )
    text = describe_failure(RuntimeError(nasty))
    for secret in ("sk-ant-abcdefghijklmnop", "abc.def-ghi12345", "ghp_abcdefghijklmnopqrstu"):
        assert secret not in text
    assert "\n" not in text and "ANTHROPIC_API_KEY=[hidden]" in text
    assert len(shorten("x " * 5000)) <= MAX_LEN
    assert redact("nothing to hide") == "nothing to hide"


# --- the manager -----------------------------------------------------------------------------


@pytest.fixture
def setup() -> tuple[ControlManager, FakeProvider]:
    provider = FakeProvider()
    return ControlManager({"fake": provider}, AskPolicy.defaults(), start_timeout=0.2), provider


async def test_failed_start_reports_the_reason_and_can_be_retried(
    setup: tuple[ControlManager, FakeProvider], tmp_path: Path
) -> None:
    manager, provider = setup
    provider.fail_create = True
    spec = NewSession(cwd=str(tmp_path), name="Mine", model="m1", prompt="go")
    sid = await manager.create("fake", spec, "allow-all")
    await manager.held[("fake", sid)].task  # type: ignore[misc]
    row = manager.list()[0]
    assert (row["state"], row["error"]) == ("failed", "RuntimeError: boom")
    assert manager.stubs()[0].state == "failed"  # still listed, so it can be found and dismissed

    provider.fail_create = False
    new_sid = await manager.retry("fake", sid)
    await manager.held[("fake", new_sid)].task  # type: ignore[misc]
    assert ("fake", sid) not in manager.held  # the failed one is gone
    again = manager.list()[0]
    assert (again["id"], again["state"], again["mode"], again["name"]) == (
        new_sid,
        "ready",
        "allow-all",
        "Mine",
    )
    assert provider.created[0].sent[0][0] == "go"  # same settings, first message included
    with pytest.raises(ControlError) as err:
        await manager.retry("fake", new_sid)  # only a failed start can be retried
    assert err.value.status == 409


async def test_a_start_that_never_finishes_is_reported(
    setup: tuple[ControlManager, FakeProvider], tmp_path: Path
) -> None:
    manager, provider = setup
    provider.start_delay = asyncio.Event()  # never set
    sid = await manager.create("fake", NewSession(cwd=str(tmp_path)))
    assert manager.list()[0]["state"] == "starting"
    await manager.held[("fake", sid)].task  # type: ignore[misc]
    row = manager.list()[0]
    assert row["state"] == "failed" and "did not start within" in row["error"]


async def test_a_failed_first_message_leaves_the_session_usable(
    setup: tuple[ControlManager, FakeProvider], tmp_path: Path
) -> None:
    manager, provider = setup
    provider.fail_send = True
    sid = await manager.create("fake", NewSession(cwd=str(tmp_path), prompt="hi"))
    await manager.held[("fake", sid)].task  # type: ignore[misc]
    row = manager.list()[0]
    assert row["state"] == "ready"  # the agent is up; only the message did not go
    assert row["error"] == "RuntimeError: send boom"
    held = manager.held[("fake", sid)]
    assert held.controlled is not None
    provider.fail_send = False
    await manager.send("fake", sid, "again", SendOptions())
    assert manager.list()[0]["error"] == ""  # the next message clears the old error


async def test_stub_title_is_the_name_or_a_default(
    setup: tuple[ControlManager, FakeProvider], tmp_path: Path
) -> None:
    manager, _ = setup
    await manager.create("fake", NewSession(cwd=str(tmp_path), name="  Atlas  "))
    await manager.create("fake", NewSession(cwd=str(tmp_path)))
    assert sorted(s.title for s in manager.stubs()) == ["Atlas", "New session"]


# --- the HTTP API ----------------------------------------------------------------------------

HEADERS = {"X-Requested-With": "agent-ui"}


class IndexableProvider(FakeProvider):
    """A fake whose sessions can be 'written to disk' later, like a real transcript."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[SessionRecord] = []

    def scan(self, known: dict[str, int]) -> Any:
        return list(self.records)


@pytest.fixture
def api(tmp_path: Path) -> tuple[TestClient, IndexableProvider]:
    provider = IndexableProvider()
    app = create_app(
        {"fake": provider},
        frontend_dist=tmp_path / "no-dist",
        data_dir=tmp_path / "data",
        run_indexer=False,
    )
    return TestClient(app, base_url="http://127.0.0.1"), provider


def start(client: TestClient, tmp_path: Path, **body: Any) -> str:
    reply = client.post(
        "/api/control/sessions",
        json={"provider": "fake", "cwd": str(tmp_path), **body},
        headers=HEADERS,
    )
    assert reply.status_code == 200
    return str(reply.json()["id"])


def test_a_session_with_no_message_is_in_the_list_and_has_its_name(
    api: tuple[TestClient, IndexableProvider], tmp_path: Path
) -> None:
    client, _ = api
    sid = start(client, tmp_path, name="Project namer", mode="allow-all")
    items = client.get("/api/sessions").json()["items"]
    assert [i["id"] for i in items] == [sid]
    row = items[0]
    assert row["title"] == "Project namer" and row["live"] and row["owner"] == "web"
    assert row["perm_mode"] == "allow-all" and row["cwd"] == str(tmp_path.resolve())
    detail = client.get(f"/api/sessions/fake/{sid}").json()
    assert detail["session"]["title"] == "Project namer"  # the thread header shows the name
    assert client.get("/api/sessions?provider=other").json()["items"] == []
    assert client.get("/api/sessions?q=anything").json()["items"] == []  # search is index-only


def test_unnamed_session_is_called_new_session_and_sorts_to_the_top(
    api: tuple[TestClient, IndexableProvider], tmp_path: Path
) -> None:
    client, provider = api
    provider.records = [
        SessionRecord(
            "fake",
            "cccccccc-0000-4000-8000-000000000003",
            "/w",
            "r",
            "main",
            "Old one",
            "2099-01-01T00:00:00Z",
            "2099-01-01T00:00:00Z",
            1,
        )  # fmt: skip
    ]
    client.app.state.indexer.run_once()  # type: ignore[attr-defined]
    sid = start(client, tmp_path)
    items = client.get("/api/sessions").json()["items"]
    assert [i["title"] for i in items] == ["New session", "Old one"]
    assert items[0]["id"] == sid


def test_once_the_provider_has_the_session_the_stub_steps_aside(
    api: tuple[TestClient, IndexableProvider], tmp_path: Path
) -> None:
    client, provider = api
    sid = start(client, tmp_path, name="Atlas")
    provider.records = [
        SessionRecord(
            "fake",
            sid,
            str(tmp_path),
            "repo",
            "main",
            "Atlas",
            "2025-01-01T00:00:00Z",
            "2025-01-01T00:00:00Z",
            1,
        )  # fmt: skip
    ]
    client.app.state.indexer.run_once()  # type: ignore[attr-defined]
    items = client.get("/api/sessions").json()["items"]
    assert [i["id"] for i in items] == [sid]  # one row, not two
    assert items[0]["branch"] == "main"


def test_a_failed_start_is_listed_with_its_reason_and_retry_works(
    api: tuple[TestClient, IndexableProvider], tmp_path: Path
) -> None:
    client, provider = api
    provider.fail_create = True
    sid = start(client, tmp_path, name="Doomed")
    held = client.get("/api/control/sessions").json()
    assert held[0]["state"] == "failed" and held[0]["error"] == "RuntimeError: boom"
    assert client.get("/api/sessions").json()["items"][0]["state"] == "failed"
    provider.fail_create = False
    new = client.post(f"/api/control/sessions/fake/{sid}/retry", headers=HEADERS).json()["id"]
    assert new != sid
    assert [h["state"] for h in client.get("/api/control/sessions").json()] == ["ready"]
    assert (
        client.post(f"/api/control/sessions/fake/{new}/retry", headers=HEADERS).status_code == 409
    )


# --- Claude ----------------------------------------------------------------------------------


def _result(**kw: Any) -> ResultMessage:
    base: dict[str, Any] = dict(
        subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
        session_id="s",
    )  # fmt: skip
    return ResultMessage(**{**base, **kw})


def test_turn_error_reads_failed_results_and_assistant_errors() -> None:
    assert turn_error(_result()) == ""
    failed = turn_error(_result(is_error=True, result="Invalid API key", api_error_status=401))
    assert "HTTP 401" in failed and "Invalid API key" in failed
    assert "rate_limit" in turn_error(AssistantMessage(content=[], model="m", error="rate_limit"))
    assert turn_error("plain text") == ""


async def test_the_chosen_name_is_written_once_the_transcript_exists(
    claude_home: Path, tmp_path: Path
) -> None:
    """The CLI makes the transcript on the first message; naming earlier would make it for us."""
    from app.events import EventBus
    from app.gate import SessionGate
    from app.providers.claude import ClaudeProvider
    from app.providers.claude.store import find_transcript, read_meta
    from tests.conftest import SID_C1
    from tests.test_claude_control import FakeClient

    client = FakeClient(None)
    gate = SessionGate(AskPolicy.defaults(), EventBus())
    provider = ClaudeProvider(claude_home, client_factory=lambda options: client)
    sid = "dddddddd-0000-4000-8000-00000000000d"
    controlled = await provider.create(
        NewSession(cwd=str(tmp_path), session_id=sid, name="Atlas"), gate
    )
    await controlled.send("hello", SendOptions())
    await asyncio.sleep(0.05)
    assert find_transcript(claude_home, sid) is None  # nothing written, nothing invented

    # The CLI writes the transcript; the next message from it triggers the naming.
    existing = find_transcript(claude_home, SID_C1)
    assert existing is not None
    target = existing.with_name(f"{sid}.jsonl")
    target.write_text(existing.read_text())
    client.release_turn.set()
    await asyncio.sleep(0.05)
    meta = read_meta(sid, target)
    assert meta is not None and meta.title == "Atlas"
    await controlled.release()
