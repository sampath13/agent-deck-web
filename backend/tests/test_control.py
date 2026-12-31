"""The core control rules, with a fake provider: ownership, cards, Allow all, release, watcher."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.control import ControlManager
from app.errors import ControlError
from app.events import EventBus
from app.gate import SessionGate
from app.models import PermissionAsk, SendOptions
from app.perms import AskPolicy
from tests.fakes import FakeControlled, FakeProvider

Setup = tuple[ControlManager, FakeProvider]
SID = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"


def shell(cmd: str, **kw: object) -> PermissionAsk:
    return PermissionAsk(kind="shell", argument=cmd, intention="do it", tool_call_id="t1", **kw)  # type: ignore[arg-type]


@pytest.fixture
def gate() -> SessionGate:
    return SessionGate(AskPolicy.defaults(), EventBus())


async def pending_id(gate: SessionGate) -> str:
    for _ in range(50):
        if gate.pending:
            return next(iter(gate.pending))
        await asyncio.sleep(0.01)
    raise AssertionError("no card appeared")


# --- gate ------------------------------------------------------------------------------------
async def test_manual_mode_shows_a_card_and_obeys_the_answer(gate: SessionGate) -> None:
    task = asyncio.create_task(gate.ask(shell("ls")))
    rid = await pending_id(gate)
    assert gate.pending[rid].card["protected"] is False
    assert gate.resolve(rid, "allow")
    assert await task == "allow"
    assert gate.pending == {}


async def test_deny_is_returned(gate: SessionGate) -> None:
    task = asyncio.create_task(gate.ask(shell("ls")))
    gate.resolve(await pending_id(gate), "deny")
    assert await task == "deny"


async def test_allow_all_auto_approves_unprotected_but_git_push_still_asks(
    gate: SessionGate,
) -> None:
    """Acceptance criterion 4."""
    gate.set_mode("allow-all")
    assert await gate.ask(shell("make build")) == "allow"
    assert gate.auto == 1 and gate.pending == {}
    task = asyncio.create_task(
        gate.ask(shell("git push origin main", session_option="push for session"))
    )
    rid = await pending_id(gate)
    card = gate.pending[rid].card
    assert (
        card["protected"] is True and card["session_option"] is None
    )  # no "for session" on protected
    gate.resolve(rid, "deny")
    assert await task == "deny"


async def test_allow_all_still_asks_for_write_to_env_files(gate: SessionGate) -> None:
    gate.set_mode("allow-all")
    task = asyncio.create_task(gate.ask(PermissionAsk(kind="write", argument="/app/.env")))
    gate.resolve(await pending_id(gate), "deny")
    assert await task == "deny"


@pytest.mark.parametrize("flag", ["managed_approval_required", "sandbox_bypass"])
async def test_managed_and_sandbox_bypass_requests_always_ask(gate: SessionGate, flag: str) -> None:
    gate.set_mode("allow-all")
    task = asyncio.create_task(gate.ask(shell("ls", **{flag: True})))
    rid = await pending_id(gate)
    assert gate.pending[rid].card["protected"] is True
    gate.resolve(rid, "allow")
    assert await task == "allow"


async def test_session_approval_only_when_offered(gate: SessionGate) -> None:
    offered = asyncio.create_task(gate.ask(shell("ls", session_option="ls for session")))
    gate.resolve(await pending_id(gate), "allow-session")
    assert await offered == "allow-session"
    not_offered = asyncio.create_task(gate.ask(shell("ls")))
    gate.resolve(await pending_id(gate), "allow-session")
    assert await not_offered == "allow"


async def test_switching_to_allow_all_approves_pending_unprotected_only(gate: SessionGate) -> None:
    safe = asyncio.create_task(gate.ask(shell("make")))
    risky = asyncio.create_task(gate.ask(shell("git push")))
    for _ in range(50):
        if len(gate.pending) == 2:
            break
        await asyncio.sleep(0.01)
    assert gate.set_mode("allow-all") == 1
    assert await safe == "allow"
    assert not risky.done()
    gate.reject_all()
    assert await risky == "deny"


async def test_mode_change_resets_auto_count_and_validates(gate: SessionGate) -> None:
    gate.set_mode("allow-all")
    await gate.ask(shell("make"))
    gate.set_mode("manual")
    assert gate.auto == 0
    with pytest.raises(ControlError) as err:
        gate.set_mode("bypassPermissions")
    assert err.value.status == 400


async def test_working_flag_tracks_events(gate: SessionGate) -> None:
    gate.emit({"event": "x", "working": True})
    assert gate.snapshot()["working"] is True
    gate.emit({"event": "y", "working": False})
    assert gate.snapshot()["working"] is False


async def test_error_is_kept_for_the_ui_until_the_next_turn(gate: SessionGate) -> None:
    gate.emit({"event": "turn.error", "working": False, "error": "login expired"})
    assert gate.snapshot()["error"] == "login expired"
    gate.emit({"event": "ui.sent", "working": True})
    assert gate.snapshot()["error"] == ""


# --- manager ---------------------------------------------------------------------------------
@pytest.fixture
def setup() -> Setup:
    provider = FakeProvider()
    return ControlManager({"fake": provider}, AskPolicy.defaults()), provider


async def test_take_over_refused_while_a_terminal_holds_it_then_works(setup: Setup) -> None:
    """Acceptance criterion 3 (the real providers' ownership is tested in their own files)."""
    manager, provider = setup
    provider.owner = "cli"
    with pytest.raises(ControlError) as err:
        await manager.take_over("fake", SID)
    assert err.value.status == 409 and "exit it there" in err.value.detail
    provider.owner = None  # the terminal exited
    assert await manager.take_over("fake", SID) == SID
    assert [h["id"] for h in manager.list()] == [SID]


async def test_take_over_is_idempotent_and_refuses_unknown_web_holder(setup: Setup) -> None:
    manager, provider = setup
    await manager.take_over("fake", SID)
    assert await manager.take_over("fake", SID) == SID
    other = "bbbbbbbb-1111-4111-8111-bbbbbbbbbbbb"
    provider.owner = "web"  # held by a runtime we do not know about
    with pytest.raises(ControlError) as err:
        await manager.take_over("fake", other)
    assert err.value.status == 409


async def test_bad_ids_and_providers(setup: Setup) -> None:
    manager, _ = setup
    with pytest.raises(ControlError) as err:
        await manager.take_over("nope", SID)
    assert err.value.status == 404
    with pytest.raises(ControlError) as err:
        await manager.take_over("fake", "../x")
    assert err.value.status == 400
    with pytest.raises(ControlError) as err:
        await manager.send("fake", SID, "hi", SendOptions())
    assert err.value.status == 404


async def test_send_abort_and_release_returns_resume_command(setup: Setup) -> None:
    """Acceptance criterion 8 (the resume command; providers supply the real text)."""
    manager, provider = setup
    await manager.take_over("fake", SID)
    await manager.send("fake", SID, "hello", SendOptions())
    controlled = provider.created[0]
    assert controlled.sent[0][0] == "hello"
    task = asyncio.create_task(manager.held[("fake", SID)].gate.ask(shell("ls")))
    await pending_id(manager.held[("fake", SID)].gate)
    await manager.abort("fake", SID)
    assert await task == "deny"  # Stop rejects pending permissions
    assert controlled.aborted
    result = await manager.release("fake", SID)
    assert result == {"ok": True, "resume": f"fake --resume {SID}", "permissions_reset": True}
    assert manager.list() == []
    with pytest.raises(ControlError):
        await manager.send("fake", SID, "again", SendOptions())


async def test_steer_needs_a_running_turn_and_empty_prompt_rejected(setup: Setup) -> None:
    manager, _ = setup
    await manager.take_over("fake", SID)
    with pytest.raises(ControlError) as err:
        await manager.send("fake", SID, "x", SendOptions(steer=True))
    assert err.value.status == 409
    with pytest.raises(ControlError) as err:
        await manager.send("fake", SID, "  ", SendOptions())
    assert err.value.status == 400


async def test_create_runs_in_background_and_sends_first_prompt(
    setup: Setup, tmp_path: Path
) -> None:
    from app.models import NewSession

    manager, provider = setup
    provider.start_delay = asyncio.Event()
    sid = await manager.create("fake", NewSession(cwd=str(tmp_path), prompt="first"))
    assert manager.list()[0]["state"] == "starting"
    with pytest.raises(ControlError) as err:
        await manager.send("fake", sid, "too early", SendOptions())
    assert err.value.status == 409
    provider.start_delay.set()
    await manager.held[("fake", sid)].task  # type: ignore[misc]
    assert manager.list()[0]["state"] == "ready"
    assert provider.created[0].sent[0][0] == "first"
    assert provider.created[0].id == sid


async def test_failed_start_is_reported_not_raised(setup: Setup, tmp_path: Path) -> None:
    from app.models import NewSession

    manager, provider = setup
    provider.fail_create = True
    sid = await manager.create("fake", NewSession(cwd=str(tmp_path)))
    await manager.held[("fake", sid)].task  # type: ignore[misc]
    assert manager.list()[0]["state"] == "failed"
    assert manager.list()[0]["error"] == "RuntimeError: boom"


async def test_create_validates_folder_and_mode(setup: Setup, tmp_path: Path) -> None:
    from app.models import NewSession

    manager, _ = setup
    with pytest.raises(ControlError) as err:
        await manager.create("fake", NewSession(cwd=str(tmp_path / "missing")))
    assert err.value.status == 400
    with pytest.raises(ControlError) as err:
        await manager.create("fake", NewSession(cwd=str(tmp_path)), mode="bypassPermissions")
    assert err.value.status == 400


async def test_watcher_releases_a_session_a_terminal_has_opened(setup: Setup) -> None:
    manager, provider = setup
    await manager.take_over("fake", SID)
    await manager.watch_once()
    assert manager.list()  # still ours
    provider.owner = "cli"  # a terminal opened it
    await manager.watch_once()
    assert manager.list() == []
    assert provider.created[0].released


async def test_stream_sends_snapshot_events_keepalive_and_ends_on_release(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.control as control

    monkeypatch.setattr(control, "KEEPALIVE_S", 0.05)
    manager, _ = setup
    await manager.take_over("fake", SID)
    gate = manager.held[("fake", SID)].gate
    lines: list[str] = []

    async def reader() -> None:
        async for chunk in manager.stream("fake", SID):
            lines.append(chunk)

    task = asyncio.create_task(reader())
    await asyncio.sleep(0.15)  # long enough for a keepalive
    gate.emit({"event": "assistant", "working": True})
    ask = asyncio.create_task(gate.ask(shell("git push")))
    rid = await pending_id(gate)
    gate.resolve(rid, "deny")
    await ask
    await manager.release("fake", SID)
    await asyncio.wait_for(task, 2)
    kinds = [json.loads(c[6:])["type"] for c in lines if c.startswith("data: ")]
    assert kinds[0] == "snapshot"
    assert {"event", "permission.request", "permission.resolved", "released"} <= set(kinds)
    assert kinds[-1] == "released"
    assert any(c.startswith(": keepalive") for c in lines)


def test_fake_satisfies_the_contract() -> None:
    from app.providers.base import ControlledSession, SessionProvider

    assert isinstance(FakeProvider(), SessionProvider)
    assert isinstance(FakeControlled("x", None, FakeProvider()), ControlledSession)  # type: ignore[arg-type]


async def test_release_by_the_watcher_leaves_a_notice_saying_what_was_cancelled(
    setup: Setup,
) -> None:
    """A terminal taking over a working session must be explained, not silent."""
    manager, provider = setup
    await manager.take_over("fake", SID)
    manager.held[("fake", SID)].gate.emit({"event": "turn.start", "working": True})
    provider.owner = "cli"
    assert manager.notice("fake", SID) is None
    await manager.watch_once()
    notice = manager.notice("fake", SID)
    assert notice is not None
    assert notice["kind"] == "opened-elsewhere" and notice["cancelled"] is True and notice["at"]
    assert "expires" not in notice


async def test_notice_says_nothing_was_cancelled_when_idle_and_clears_on_take_over(
    setup: Setup,
) -> None:
    manager, provider = setup
    await manager.take_over("fake", SID)
    provider.owner = "cli"
    await manager.watch_once()
    notice = manager.notice("fake", SID)
    assert notice is not None and notice["cancelled"] is False
    provider.owner = None
    await manager.take_over("fake", SID)
    assert manager.notice("fake", SID) is None


async def test_a_manual_release_leaves_no_notice(setup: Setup) -> None:
    manager, _ = setup
    await manager.take_over("fake", SID)
    await manager.release("fake", SID)
    assert manager.notice("fake", SID) is None


async def test_notice_expires(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.control as control

    manager, provider = setup
    await manager.take_over("fake", SID)
    provider.owner = "cli"
    await manager.watch_once()
    monkeypatch.setattr(control, "NOTICE_TTL_S", -1.0)
    manager._notices[("fake", SID)]["expires"] = 0.0
    assert manager.notice("fake", SID) is None
