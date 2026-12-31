"""Copilot control with fake SDK objects (no ``copilot`` runtime is installed here).

Real SDK request/decision dataclasses are used, so the mapping is checked against the actual
SDK 2.0.16 types; only the runtime itself is faked.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from copilot import rpc
from copilot.session_events import (
    PermissionRequestShell,
    PermissionRequestShellCommand,
    PermissionRequestWrite,
)

from app.control import ControlManager
from app.errors import ControlError
from app.events import EventBus
from app.gate import SessionGate
from app.models import NewSession, SendOptions
from app.perms import AskPolicy
from app.providers.copilot import CopilotProvider
from app.providers.copilot.control import (
    CopilotControlled,
    CopilotRuntime,
    make_permission_handler,
    to_ask,
)
from tests.conftest import SID_EVENTS


def shell_req(
    cmd: str, *, offer: bool = True, managed: bool | None = None, bypass: bool | None = None
) -> Any:
    return PermissionRequestShell(
        can_offer_session_approval=offer,
        commands=[PermissionRequestShellCommand(identifier=cmd.split()[0], read_only=False)],
        full_command_text=cmd,
        has_write_file_redirection=False,
        intention="run it",
        possible_paths=[],
        possible_urls=[],
        managed_approval_required=managed,
        request_sandbox_bypass=bypass,
        tool_call_id="tc1",
    )


def write_req(path: str) -> Any:
    return PermissionRequestWrite(
        can_offer_session_approval=True,
        diff="d",
        file_name=path,
        intention="edit",
        tool_call_id="tc2",
    )


@pytest.fixture
def gate() -> SessionGate:
    return SessionGate(AskPolicy.defaults(), EventBus())


async def answer(gate: SessionGate, task: asyncio.Task[Any], decision: str) -> Any:
    for _ in range(100):
        if gate.pending:
            break
        await asyncio.sleep(0.01)
    gate.resolve(next(iter(gate.pending)), decision)  # type: ignore[arg-type]
    return await task


# --- request mapping -----------------------------------------------------------------------------
def test_shell_request_maps_to_ask() -> None:
    ask = to_ask(shell_req("make build"))
    assert (ask.kind, ask.argument, ask.intention, ask.tool_call_id) == (
        "shell",
        "make build",
        "run it",
        "tc1",
    )
    assert ask.session_option and "make" in ask.session_option
    assert not ask.managed_approval_required and not ask.sandbox_bypass


def test_session_option_only_when_runtime_offers_it() -> None:
    assert to_ask(shell_req("make", offer=False)).session_option is None


def test_managed_and_sandbox_flags_are_carried() -> None:
    ask = to_ask(shell_req("ls", managed=True, bypass=True))
    assert ask.managed_approval_required and ask.sandbox_bypass


def test_write_request_maps_to_write_ask() -> None:
    ask = to_ask(write_req("/a/.env"))
    assert (ask.kind, ask.argument) == ("write", "/a/.env")


def test_unknown_request_kind_is_an_other_ask() -> None:
    ask = to_ask(SimpleNamespace(kind="hook", tool_call_id="x"))
    assert ask.kind == "other"


# --- handler: decisions and fail-closed ----------------------------------------------------
async def test_allow_returns_approve_once(gate: SessionGate) -> None:
    handler = make_permission_handler(gate)
    result = await answer(gate, asyncio.create_task(handler(shell_req("make"), {})), "allow")
    assert isinstance(result, rpc.PermissionDecisionApproveOnce)


async def test_deny_returns_reject_with_feedback(gate: SessionGate) -> None:
    handler = make_permission_handler(gate)
    result = await answer(gate, asyncio.create_task(handler(shell_req("make"), {})), "deny")
    assert isinstance(result, rpc.PermissionDecisionReject) and result.feedback


async def test_allow_session_builds_a_typed_session_approval(gate: SessionGate) -> None:
    handler = make_permission_handler(gate)
    result = await answer(
        gate, asyncio.create_task(handler(shell_req("make"), {})), "allow-session"
    )
    assert isinstance(result, rpc.PermissionDecisionApproveForSession)
    assert isinstance(result.approval, rpc.PermissionDecisionApproveForSessionApprovalCommands)
    assert result.approval.command_identifiers == ["make"]
    written = await answer(
        gate, asyncio.create_task(handler(write_req("/a/x.py"), {})), "allow-session"
    )
    assert isinstance(written.approval, rpc.PermissionDecisionApproveForSessionApprovalWrite)


async def test_criterion_4_allow_all_still_asks_for_git_push(gate: SessionGate) -> None:
    gate.set_mode("allow-all")
    handler = make_permission_handler(gate)
    assert isinstance(
        await handler(shell_req("make"), {}), rpc.PermissionDecisionApproveOnce
    )  # auto
    task = asyncio.create_task(handler(shell_req("git push origin main"), {}))
    for _ in range(100):
        if gate.pending:
            break
        await asyncio.sleep(0.01)
    card = next(iter(gate.pending.values())).card
    assert card["protected"] is True and card["session_option"] is None
    gate.resolve(card["id"], "allow-session")  # cannot be granted for the session
    assert isinstance(await task, rpc.PermissionDecisionApproveOnce)


async def test_allow_all_still_asks_for_env_file_edits_and_managed_requests(
    gate: SessionGate,
) -> None:
    gate.set_mode("allow-all")
    handler = make_permission_handler(gate)
    for request in (
        write_req("/app/.env.production"),
        shell_req("ls", managed=True),
        shell_req("ls", bypass=True),
    ):
        task = asyncio.create_task(handler(request, {}))
        assert isinstance(await answer(gate, task, "deny"), rpc.PermissionDecisionReject)


async def test_handler_rejects_when_anything_goes_wrong(gate: SessionGate) -> None:
    class Broken(SessionGate):
        async def ask(self, ask: Any) -> Any:
            raise RuntimeError("boom")

    handler = make_permission_handler(Broken(AskPolicy.defaults(), EventBus()))
    assert isinstance(await handler(shell_req("ls"), {}), rpc.PermissionDecisionReject)
    assert isinstance(await handler(object(), {}), rpc.PermissionDecisionReject)  # garbage in


# --- controlled session --------------------------------------------------------------------------
class FakeRpcCalls:
    def __init__(self, log: list[tuple[str, Any]]) -> None:
        self.agent = SimpleNamespace(select=self._rec("agent.select", log))
        self.history = SimpleNamespace(compact=self._rec("compact", log))

    @staticmethod
    def _rec(name: str, log: list[tuple[str, Any]]) -> Any:
        async def call(*a: Any, **kw: Any) -> None:
            log.append((name, kw or a))

        return call


class FakeSession:
    def __init__(self, fail_switch: str = "") -> None:
        self.log: list[tuple[str, Any]] = []
        self.handlers: list[Any] = []
        self.rpc = FakeRpcCalls(self.log)
        self.permission_mode_result: Any = None
        self.fail_switch = fail_switch

    def on(self, handler: Any) -> None:
        self.handlers.append(handler)

    async def send(self, prompt: str, **kw: Any) -> str:
        self.log.append(("send", (prompt, kw)))
        return "req"

    async def switch_model(self, model: str, **kw: Any) -> None:
        if self.fail_switch:
            raise RuntimeError(self.fail_switch)
        self.log.append(("switch_model", (model, kw)))

    async def abort(self) -> None:
        self.log.append(("abort", ()))

    async def disconnect(self) -> None:
        self.log.append(("disconnect", ()))


async def test_send_steer_model_agent_and_event_tracking(gate: SessionGate) -> None:
    session = FakeSession()
    controlled = CopilotControlled("sid-1", session, gate)
    await controlled.send("hi", SendOptions())
    chosen: dict[str, Any] = {
        "model": "m",
        "effort": "high",
        "tier": "long_context",
        "agent": "reviewer",
    }
    await controlled.send("steer", SendOptions(steer=True, **chosen))
    assert session.log[-1] == ("send", ("steer", {"mode": "immediate"}))  # no switch
    session.log.pop()
    await controlled.send("now", SendOptions(**chosen))
    names = [n for n, _ in session.log]
    assert names == ["send", "switch_model", "agent.select", "send"]
    assert session.log[0][1] == ("hi", {"mode": None})
    assert session.log[1][1] == ("m", {"reasoning_effort": "high", "context_tier": "long_context"})
    assert session.log[3][1] == ("now", {"mode": None})
    await controlled.send("again", SendOptions(model="m", effort="high", tier="long_context"))
    assert [n for n, _ in session.log].count("switch_model") == 1  # unchanged: no switch

    class SessionIdleData: ...

    class AssistantTurnStartData: ...

    session.handlers[0](SimpleNamespace(data=AssistantTurnStartData(), agent_id=None))
    assert gate.working is True
    session.handlers[0](SimpleNamespace(data=SessionIdleData(), agent_id=None))
    assert gate.working is False


async def test_needs_compaction_is_a_409_then_compact_and_retry(gate: SessionGate) -> None:
    controlled = CopilotControlled(
        "sid-1", FakeSession(fail_switch="context needs compaction"), gate
    )
    with pytest.raises(ControlError) as err:
        await controlled.send("x", SendOptions(model="big"))
    assert err.value.status == 409 and err.value.detail.startswith("NEEDS_COMPACTION:")
    session = FakeSession()
    await CopilotControlled("sid-2", session, gate).send(
        "x", SendOptions(model="big", compact=True)
    )
    assert [n for n, _ in session.log][:2] == ["compact", "switch_model"]


async def test_abort_and_release_return_the_resume_command(gate: SessionGate) -> None:
    """Acceptance criterion 8 for Copilot."""
    session = FakeSession()
    controlled = CopilotControlled("sid-9", session, gate)
    await controlled.abort()
    assert await controlled.release() == "copilot --resume sid-9"
    assert [n for n, _ in session.log] == ["abort", "disconnect"]


# --- provider -------------------------------------------------------------------------------------
class FakeClient:
    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.resumed: list[tuple[str, dict[str, Any]]] = []
        self.session = FakeSession()
        self.started = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.started = False

    async def create_session(self, **kw: Any) -> FakeSession:
        self.created.append(kw)
        return self.session

    async def resume_session(self, sid: str, **kw: Any) -> FakeSession:
        self.resumed.append((sid, kw))
        return self.session


@pytest.fixture
def client() -> FakeClient:
    return FakeClient()


async def test_create_passes_spec_to_sdk_with_manual_permissions(
    copilot_home: Path, gate: SessionGate, client: FakeClient, tmp_path: Path
) -> None:
    provider = CopilotProvider(copilot_home, runtime=CopilotRuntime(lambda: client))
    spec = NewSession(
        cwd=str(tmp_path),
        session_id="s-1",
        model="m",
        name="n",
        effort="low",
        tier="default",
        agent="a",
    )
    controlled = await provider.create(spec, gate)
    kw = client.created[0]
    assert client.started and controlled.id == "s-1"
    assert (kw["session_id"], kw["working_directory"], kw["model"], kw["name"]) == (
        "s-1",
        str(tmp_path),
        "m",
        "n",
    )
    assert kw["inference"] == {"reasoning_effort": "low", "context_tier": "default"}
    assert kw["agents"] == {"selected": "a"} and kw["enable_config_discovery"] is True
    assert kw["permissions"]["mode"] == "manual" and callable(kw["permissions"]["on_request"])


async def test_take_over_resumes_with_manual_mode(
    copilot_home: Path, gate: SessionGate, client: FakeClient
) -> None:
    provider = CopilotProvider(copilot_home, runtime=CopilotRuntime(lambda: client))
    controlled = await provider.take_over(SID_EVENTS, gate)
    sid, kw = client.resumed[0]
    assert (
        sid == SID_EVENTS and controlled.id == SID_EVENTS and kw["permissions"]["mode"] == "manual"
    )


async def test_take_over_fails_closed_if_manual_mode_not_applied(
    copilot_home: Path, gate: SessionGate, client: FakeClient
) -> None:
    client.session.permission_mode_result = SimpleNamespace(applied=False)
    provider = CopilotProvider(copilot_home, runtime=CopilotRuntime(lambda: client))
    with pytest.raises(ControlError) as err:
        await provider.take_over(SID_EVENTS, gate)
    assert err.value.status == 409
    assert ("disconnect", ()) in client.session.log  # not kept


async def test_criterion_3_terminal_held_copilot_session_is_read_only_until_it_exits(
    copilot_home: Path, client: FakeClient
) -> None:
    """Take-over is 409 while a foreign process holds it (even idle >2h); allowed after."""
    import os
    import time

    folder = copilot_home / "session-state" / SID_EVENTS
    lock = folder / "inuse.1.lock"  # pid 1 is alive and is never our child
    lock.write_text("")
    old = time.time() - 3 * 3600
    os.utime(folder / "events.jsonl", (old, old))
    manager = ControlManager(
        {"copilot": CopilotProvider(copilot_home, runtime=CopilotRuntime(lambda: client))},
        AskPolicy.defaults(),
    )
    with pytest.raises(ControlError) as err:
        await manager.take_over("copilot", SID_EVENTS)
    assert err.value.status == 409 and not client.resumed
    lock.unlink()  # the terminal exited
    assert await manager.take_over("copilot", SID_EVENTS) == SID_EVENTS
    assert client.resumed


async def test_runtime_is_started_once_and_stopped(client: FakeClient) -> None:
    runtime = CopilotRuntime(lambda: client)
    assert await runtime.client() is await runtime.client()
    await runtime.close()
    assert client.started is False
