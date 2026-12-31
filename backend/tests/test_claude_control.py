"""Milestone 4, Claude Code control.

Part 1 (unit): the options, hook and permission callbacks, with a fake client.
Part 2 (integration): the REAL ``claude`` binary, pointed at a local fake Anthropic API, proves that
a settings allow rule cannot skip the card (acceptance criteria 4 and 10 for Claude).
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny, ToolPermissionContext

from app.errors import ControlError
from app.events import EventBus
from app.gate import SessionGate
from app.models import NewSession, SendOptions
from app.perms import AskPolicy
from app.providers.claude import ClaudeProvider
from app.providers.claude.control import ClaudeControlled, build_options, classify
from tests.conftest import SID_C1
from tests.fake_anthropic import FakeAnthropic

# --- unit ------------------------------------------------------------------------------------


@pytest.fixture
def gate() -> SessionGate:
    return SessionGate(AskPolicy.defaults(), EventBus())


def ctx(**kw: Any) -> ToolPermissionContext:
    return ToolPermissionContext(tool_use_id="tu1", **kw)


def test_classify() -> None:
    assert classify("Bash", {"command": "ls"}) == ("shell", "ls")
    assert classify("Edit", {"file_path": "/a/.env"}) == ("write", "/a/.env")
    assert classify("NotebookEdit", {"notebook_path": "/a/n.ipynb"}) == ("write", "/a/n.ipynb")
    assert classify("WebFetch", {"url": "x"}) == ("other", "WebFetch")


def test_options_never_bypass_permissions(gate: SessionGate, tmp_path: Path) -> None:
    options = build_options(cwd=str(tmp_path), gate=gate)
    assert options.permission_mode == "default"
    matcher = options.hooks["PreToolUse"][0]  # type: ignore[index]
    assert matcher.on_failure == "block"  # a failing hook blocks the call instead of allowing it
    assert matcher.matcher is None  # applies to every tool, MCP tools included
    assert options.can_use_tool is not None


def test_options_pass_resume_session_model_effort(gate: SessionGate, tmp_path: Path) -> None:
    o = build_options(
        cwd=str(tmp_path), gate=gate, resume="r", session_id=None, model="m", effort="high"
    )
    assert (o.resume, o.model, o.effort) == ("r", "m", "high")
    assert build_options(cwd=str(tmp_path), gate=gate, effort="bogus").effort is None


async def test_hook_asks_for_protected_and_has_no_opinion_otherwise(
    gate: SessionGate, tmp_path: Path
) -> None:
    hook: Any = build_options(cwd=str(tmp_path), gate=gate).hooks["PreToolUse"][0].hooks[0]  # type: ignore[index]
    asked = await hook({"tool_name": "Bash", "tool_input": {"command": "git -C x push"}}, "t", None)
    assert asked["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert asked["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert await hook({"tool_name": "Bash", "tool_input": {"command": "ls"}}, "t", None) == {}
    env_write = await hook(
        {"tool_name": "Write", "tool_input": {"file_path": "/a/.env"}}, "t", None
    )
    assert env_write["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert (
        await hook({"tool_name": "Write", "tool_input": {"file_path": "/a/x.py"}}, "t", None) == {}
    )
    assert await hook({}, "t", None) == {}  # malformed input: no opinion, no crash


async def test_can_use_tool_maps_decisions(gate: SessionGate, tmp_path: Path) -> None:
    callback: Any = build_options(cwd=str(tmp_path), gate=gate).can_use_tool
    assert callback is not None

    async def answer(decision: str, **ctx_kw: Any) -> Any:
        task = asyncio.create_task(callback("Bash", {"command": "make"}, ctx(**ctx_kw)))
        for _ in range(50):
            if gate.pending:
                break
            await asyncio.sleep(0.01)
        gate.resolve(next(iter(gate.pending)), decision)  # type: ignore[arg-type]
        return await task

    assert isinstance(await answer("allow"), PermissionResultAllow)
    assert isinstance(await answer("deny"), PermissionResultDeny)
    suggestions: Any = ["rule"]
    allowed = await answer("allow-session", suggestions=suggestions)
    assert isinstance(allowed, PermissionResultAllow) and allowed.updated_permissions == suggestions


async def test_can_use_tool_denies_when_permission_handling_fails(tmp_path: Path) -> None:
    class Broken(SessionGate):
        async def ask(self, ask: Any) -> Any:
            raise RuntimeError("boom")

    callback = build_options(
        cwd=str(tmp_path), gate=Broken(AskPolicy.defaults(), EventBus())
    ).can_use_tool
    assert callback is not None
    result = await callback("Bash", {"command": "ls"}, ctx())
    assert isinstance(result, PermissionResultDeny)


class FakeClient:
    def __init__(self, options: Any) -> None:
        self.options = options
        self.connected = self.disconnected = self.interrupted = False
        self.prompts: list[str] = []
        self.release_turn = asyncio.Event()

    async def connect(self) -> None:
        self.connected = True

    async def query(self, prompt: str) -> None:
        self.prompts.append(prompt)

    async def receive_response(self) -> AsyncIterator[str]:
        yield "message"
        await self.release_turn.wait()

    async def interrupt(self) -> None:
        self.interrupted = True
        self.release_turn.set()

    async def disconnect(self) -> None:
        self.disconnected = True


async def test_controlled_session_lifecycle(gate: SessionGate, tmp_path: Path) -> None:
    client = FakeClient(None)
    controlled = ClaudeControlled("sid-1", client, gate)
    await controlled.send("hello", SendOptions())
    assert client.prompts == ["hello"] and gate.working
    with pytest.raises(ControlError) as err:
        await controlled.send("second", SendOptions())  # one turn at a time
    assert err.value.status == 409
    await controlled.abort()
    assert client.interrupted
    await asyncio.sleep(0.05)
    assert gate.working is False
    assert await controlled.release() == "claude --resume sid-1"  # criterion 8
    assert client.disconnected


async def test_take_over_resumes_in_the_sessions_folder(
    claude_home: Path, gate: SessionGate
) -> None:
    clients: list[FakeClient] = []

    def factory(options: Any) -> FakeClient:
        clients.append(FakeClient(options))
        return clients[-1]

    provider = ClaudeProvider(claude_home, client_factory=factory)
    controlled = await provider.take_over(SID_C1, gate)
    assert controlled.id == SID_C1
    assert clients[0].connected
    assert clients[0].options.resume == SID_C1
    assert clients[0].options.cwd == "/work/claude-demo"
    assert clients[0].options.permission_mode == "default"


async def test_take_over_refused_on_unsupported_or_unreadable_status(
    claude_home: Path, gate: SessionGate
) -> None:
    provider = ClaudeProvider(claude_home, client_factory=FakeClient)
    (claude_home / "sessions" / "1.json").write_text(
        "{ broken"
    )  # pid 1 is alive: unreadable holder
    with pytest.raises(ControlError) as err:
        await provider.take_over(SID_C1, gate)
    assert err.value.status == 409
    (claude_home / "sessions" / "1.json").write_text(
        json.dumps({"pid": 1, "sessionId": "other", "status": "idle", "version": "2.0.1"})
    )
    with pytest.raises(ControlError):
        await provider.take_over(SID_C1, gate)  # an old Claude Code is holding something


async def test_create_uses_the_given_session_id(
    claude_home: Path, gate: SessionGate, tmp_path: Path
) -> None:
    clients: list[FakeClient] = []

    def factory(options: Any) -> FakeClient:
        clients.append(FakeClient(options))
        return clients[-1]

    sid = str(uuid.uuid4())
    controlled = await ClaudeProvider(claude_home, client_factory=factory).create(
        NewSession(cwd=str(tmp_path), session_id=sid, model="sonnet", effort="low"), gate
    )
    assert controlled.id == sid
    assert (clients[0].options.session_id, clients[0].options.model) == (sid, "sonnet")


# --- integration: the real claude binary ---------------------------------------------------------

import claude_agent_sdk  # noqa: E402

BUNDLED = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"
needs_cli = pytest.mark.skipif(not BUNDLED.exists(), reason="bundled claude binary not present")


class Run:
    """The outcome of one scripted session."""

    def __init__(self) -> None:
        self.cards: list[dict[str, Any]] = []
        self.api_requests: list[dict[str, Any]] = []
        self.gate: SessionGate | None = None

    @property
    def tool_result_text(self) -> str:
        return json.dumps(self.api_requests[-1]) if len(self.api_requests) > 1 else ""


async def run_scripted(
    tmp_path: Path,
    tool: str,
    tool_input: dict[str, Any],
    *,
    allow_rules: list[str],
    mode: str = "manual",
    answer: str = "deny",
) -> Run:
    cfg, home, repo = tmp_path / "cfg", tmp_path / "home", tmp_path / "repo"
    for d in (cfg, home, repo):
        d.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (cfg / "settings.json").write_text(json.dumps({"permissions": {"allow": allow_rules}}))
    run = Run()
    with FakeAnthropic(tool, tool_input) as fake:
        env = {
            "ANTHROPIC_BASE_URL": fake.url,
            "ANTHROPIC_API_KEY": "sk-test-not-real",
            "CLAUDE_CONFIG_DIR": str(cfg),
            "HOME": str(home),
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        provider = ClaudeProvider(cfg, env=env)
        gate = SessionGate(AskPolicy.defaults(), EventBus())
        gate.mode = mode
        run.gate = gate
        sid = str(uuid.uuid4())
        controlled = await provider.create(NewSession(cwd=str(repo), session_id=sid), gate)
        try:
            await controlled.send("please do it", SendOptions())
            deadline = asyncio.get_running_loop().time() + 90
            seen_working = False
            while asyncio.get_running_loop().time() < deadline:
                if gate.pending:
                    rid, pending = next(iter(gate.pending.items()))
                    run.cards.append(dict(pending.card))
                    gate.resolve(rid, answer)  # type: ignore[arg-type]
                seen_working = seen_working or gate.working
                if seen_working and not gate.working and not gate.pending:
                    break
                await asyncio.sleep(0.05)
            else:
                pytest.fail("session did not finish in time")
        finally:
            await controlled.release()
        run.api_requests = fake.requests
        run.repo = repo  # type: ignore[attr-defined]
    return run


@needs_cli
async def test_criterion_10_settings_allow_rule_cannot_skip_git_push_card(tmp_path: Path) -> None:
    run = await run_scripted(
        tmp_path,
        "Bash",
        {"command": "git push", "description": "push"},
        allow_rules=["Bash(git push:*)"],
    )
    assert len(run.cards) == 1, "the card was skipped"
    card = run.cards[0]
    assert card["kind"] == "shell" and card["command"] == "git push"
    assert card["protected"] is True and card["session_option"] is None
    assert "Denied by the user in the web UI" in run.tool_result_text  # deny was obeyed


@needs_cli
async def test_criterion_4_allow_all_still_shows_git_push_card_for_claude(tmp_path: Path) -> None:
    run = await run_scripted(
        tmp_path,
        "Bash",
        {"command": "git push origin main", "description": "push"},
        allow_rules=["Bash(git push:*)", "Bash"],
        mode="allow-all",
    )
    assert len(run.cards) == 1 and run.cards[0]["protected"] is True


@needs_cli
async def test_allow_all_auto_approves_an_unprotected_command(tmp_path: Path) -> None:
    run = await run_scripted(
        tmp_path,
        "Bash",
        {"command": "touch made.txt", "description": "make a file"},
        allow_rules=[],
        mode="allow-all",
    )
    assert run.cards == []
    assert run.gate is not None and run.gate.auto == 1
    assert (run.repo / "made.txt").exists()  # type: ignore[attr-defined]


@needs_cli
async def test_manual_mode_shows_a_card_for_an_unprotected_command(tmp_path: Path) -> None:
    run = await run_scripted(
        tmp_path,
        "Bash",
        {"command": "touch made.txt", "description": "make a file"},
        allow_rules=[],
        answer="allow",
    )
    assert len(run.cards) == 1 and run.cards[0]["protected"] is False
    assert (run.repo / "made.txt").exists()  # type: ignore[attr-defined]


@needs_cli
async def test_denied_card_does_not_run_the_command(tmp_path: Path) -> None:
    run = await run_scripted(
        tmp_path,
        "Bash",
        {"command": "touch made.txt", "description": "make a file"},
        allow_rules=[],
        answer="deny",
    )
    assert len(run.cards) == 1
    assert not (run.repo / "made.txt").exists()  # type: ignore[attr-defined]


@needs_cli
async def test_write_to_env_file_always_asks_even_with_a_write_allow_rule(tmp_path: Path) -> None:
    target = tmp_path / "repo" / ".env"
    run = await run_scripted(
        tmp_path,
        "Write",
        {"file_path": str(target), "content": "SECRET=1\n"},
        allow_rules=["Write", "Edit"],
        mode="allow-all",
    )
    assert (
        len(run.cards) == 1
        and run.cards[0]["kind"] == "write"
        and run.cards[0]["protected"] is True
    )
    assert not target.exists()


@needs_cli
async def test_real_cli_session_gets_the_name_the_person_typed(tmp_path: Path) -> None:
    """End to end against the real binary: the list title is the Name, not the first prompt."""
    cfg, home, repo = tmp_path / "cfg", tmp_path / "home", tmp_path / "repo"
    for d in (cfg, home, repo):
        d.mkdir()
    with FakeAnthropic("Bash", {"command": "true", "description": "noop"}) as fake:
        env = {
            "ANTHROPIC_BASE_URL": fake.url,
            "ANTHROPIC_API_KEY": "sk-test-not-real",
            "CLAUDE_CONFIG_DIR": str(cfg),
            "HOME": str(home),
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
        provider = ClaudeProvider(cfg, env=env)
        gate = SessionGate(AskPolicy.defaults(), EventBus())
        gate.mode = "allow-all"
        sid = str(uuid.uuid4())
        controlled = await provider.create(
            NewSession(cwd=str(repo), session_id=sid, name="Atlas rename"), gate
        )
        try:
            await controlled.send("do the thing", SendOptions())
            deadline = asyncio.get_running_loop().time() + 90
            seen = False
            while asyncio.get_running_loop().time() < deadline:
                seen = seen or gate.working
                if seen and not gate.working:
                    break
                await asyncio.sleep(0.05)
        finally:
            await controlled.release()
    titles = {r.id: r.title for r in provider.scan({})}
    assert titles[sid] == "Atlas rename"
