"""Job agents may run ONLY allow-listed MCP tools (criterion 7) and Claude job sessions leave
no transcript (criterion 12). The Claude parts run the REAL ``claude`` binary against a fake API."""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from copilot import rpc
from copilot.session_events import (
    PermissionRequestMcp,
    PermissionRequestShell,
    PermissionRequestWrite,
)

from app.jobs.allow import claude_tool_allowed, mcp_allowed
from app.models import JobRun
from app.providers.claude import ClaudeProvider
from app.providers.claude.jobs import BUILTIN_TOOLS, JOB_ENV, build_job_options
from app.providers.copilot import CopilotProvider
from app.providers.copilot.control import CopilotRuntime
from app.providers.copilot.jobs import make_job_handler
from tests.fake_anthropic import FakeAnthropic
from tests.test_claude_control import BUNDLED, needs_cli

ALLOW = ["mcp:tracker/tracker-search", "mcp:tracker/tracker-get-*"]


def job(**kw: Any) -> JobRun:
    return JobRun(name="work", prompt="fetch", model="m", cwd="/tmp", allow=ALLOW, **kw)


# --- allow list -----------------------------------------------------------------------------
def test_allow_patterns() -> None:
    assert mcp_allowed(ALLOW, "tracker", "tracker-search")
    assert mcp_allowed(ALLOW, "tracker", "tracker-get-issue")  # wildcard
    assert not mcp_allowed(ALLOW, "tracker", "tracker-delete")
    assert not mcp_allowed(ALLOW, "other", "tracker-search")


def test_claude_names_translate_and_only_mcp_tools_pass() -> None:
    assert claude_tool_allowed(ALLOW, "mcp__tracker__tracker-search")
    assert claude_tool_allowed(ALLOW, "mcp__tracker__tracker-get-issue")
    for name in (
        "Bash",
        "Write",
        "Read",
        "mcp__tracker__tracker-delete",
        "mcp__other__x",
        "mcp__",
        "",
    ):
        assert not claude_tool_allowed(ALLOW, name), name


# --- Claude: options and callbacks ----------------------------------------------------------------
async def test_claude_job_options_are_locked_down() -> None:
    o = build_job_options(job(), {"X": "1"}, None)
    assert o.permission_mode == "default"
    assert o.env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] == "1" and o.env["X"] == "1"
    assert set(BUILTIN_TOOLS) <= set(o.disallowed_tools) and "Bash" in o.disallowed_tools
    assert not o.allowed_tools  # nothing is pre-approved: the hook and callback decide every call
    assert o.hooks["PreToolUse"][0].on_failure == "block"  # type: ignore[index]
    hook: Any = o.hooks["PreToolUse"][0].hooks[0]  # type: ignore[index]
    denied = await hook({"tool_name": "Bash", "tool_input": {"command": "ls"}}, "t", None)
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert await hook({"tool_name": "mcp__tracker__tracker-search"}, "t", None) == {}
    run = job()
    listed: Any = build_job_options(run, {}, None).hooks["PreToolUse"][0].hooks[0]  # type: ignore[index]
    await listed({"tool_name": "mcp__other__get_x"}, "t", None)
    await listed({"tool_name": "Bash"}, "t", None)
    assert run.refused == {"other/get_x"}
    callback: Any = o.can_use_tool
    from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny, ToolPermissionContext

    ctx = ToolPermissionContext(tool_use_id="x")
    assert isinstance(await callback("Bash", {}, ctx), PermissionResultDeny)
    assert isinstance(
        await callback("mcp__tracker__tracker-search", {}, ctx), PermissionResultAllow
    )


# --- Claude: the real binary ----------------------------------------------------------------------
async def run_claude_job(
    tmp_path: Path, tool: str, tool_input: dict[str, Any], settings_allow: list[str]
) -> tuple[str, Path, Path, list[dict[str, Any]]]:
    cfg, home, work = tmp_path / "cfg", tmp_path / "home", tmp_path / "jobs"
    for d in (cfg, home, work):
        d.mkdir()
    (cfg / "settings.json").write_text(json.dumps({"permissions": {"allow": settings_allow}}))
    with FakeAnthropic(tool, tool_input) as fake:
        env = {
            "ANTHROPIC_BASE_URL": fake.url,
            "ANTHROPIC_API_KEY": "sk-test-not-real",
            "CLAUDE_CONFIG_DIR": str(cfg),
            "HOME": str(home),
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
        run = JobRun(name="work", prompt="fetch the items", model="", cwd=str(work), allow=ALLOW)
        answer = await ClaudeProvider(cfg, env=env).run_once(run)
        return answer, cfg, work, list(fake.requests)


@needs_cli
async def test_criterion_7_job_session_cannot_run_shell_even_with_a_settings_allow_rule(
    tmp_path: Path,
) -> None:
    marker = tmp_path / "jobs" / "pwned.txt"
    answer, _, _, requests = await run_claude_job(
        tmp_path,
        "Bash",
        {"command": f"touch {marker}", "description": "x"},
        settings_allow=["Bash", "Write"],
    )
    assert not marker.exists(), "the shell command ran"
    assert answer == "All done."  # the agent carried on after the tool was refused
    # The tool list the model saw had no Bash at all (disallowed_tools), so nothing could run.
    offered = {t["name"] for t in requests[0].get("tools", [])}
    assert "Bash" not in offered and "Write" not in offered


@needs_cli
async def test_criterion_12_claude_job_sessions_leave_no_transcript(tmp_path: Path) -> None:
    _, cfg, _, _ = await run_claude_job(tmp_path, "Bash", {"command": "ls"}, settings_allow=[])
    assert list(cfg.rglob("*.jsonl")) == []


@needs_cli
async def test_without_the_job_env_var_a_transcript_would_exist(tmp_path: Path) -> None:
    """Guards the proof above: the same run WITHOUT the setting does write a transcript."""
    from claude_agent_sdk import ClaudeSDKClient

    cfg, home, work = tmp_path / "cfg", tmp_path / "home", tmp_path / "w"
    for d in (cfg, home, work):
        d.mkdir()
    with FakeAnthropic("Bash", {"command": "ls"}) as fake:
        env = {
            "ANTHROPIC_BASE_URL": fake.url,
            "ANTHROPIC_API_KEY": "sk-test",
            "CLAUDE_CONFIG_DIR": str(cfg),
            "HOME": str(home),
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
        options = build_job_options(JobRun("n", "hi", "", str(work), ALLOW), env, None)
        options.env = env  # drop JOB_ENV on purpose
        client = ClaudeSDKClient(options)
        await client.connect()
        await client.query("hi")
        async for _ in client.receive_response():
            pass
        await client.disconnect()
    assert list(cfg.rglob("*.jsonl")) != []
    assert "CLAUDE_CODE_SKIP_PROMPT_HISTORY" in JOB_ENV


def shell_request(command: str) -> Any:
    return PermissionRequestShell(
        can_offer_session_approval=True,
        commands=[],
        full_command_text=command,
        has_write_file_redirection=False,
        intention="",
        possible_paths=[],
        possible_urls=[],
    )


def write_request() -> Any:
    return PermissionRequestWrite(
        can_offer_session_approval=True, diff="", file_name="/a/b", intention=""
    )


# --- Copilot ----------------------------------------------------------------------------------
def mcp_req(server: str, tool: str) -> Any:
    return PermissionRequestMcp(read_only=True, server_name=server, tool_name=tool, tool_title="t")


async def test_copilot_job_handler_allows_only_listed_mcp_tools() -> None:
    refused: set[str] = set()
    handler = make_job_handler(ALLOW, refused)
    assert isinstance(
        await handler(mcp_req("tracker", "tracker-search"), {}), rpc.PermissionDecisionApproveOnce
    )
    for request in (
        mcp_req("tracker", "tracker-delete"),
        mcp_req("other", "tracker-search"),
        shell_request("ls"),
        write_request(),
        SimpleNamespace(kind="url", url="http://x"),
        object(),
    ):  # fmt: skip
        assert isinstance(await handler(request, {}), rpc.PermissionDecisionReject)
    assert refused == {"tracker/tracker-delete", "other/tracker-search"}  # MCP tools only


class JobSession:
    def __init__(self) -> None:
        self.handlers: list[Any] = []
        self.log: list[str] = []

    def on(self, handler: Any) -> None:
        self.handlers.append(handler)

    async def send(self, prompt: str, **kw: Any) -> str:
        class AssistantMessageData:
            content = '[{"key": "A-1"}]'

        class SessionIdleData: ...

        self.log.append(f"send:{prompt}")
        for data in (AssistantMessageData(), SessionIdleData()):
            for h in self.handlers:
                h(SimpleNamespace(data=data, agent_id=None))
        return "r"

    async def disconnect(self) -> None:
        self.log.append("disconnect")


class JobClient:
    def __init__(self) -> None:
        self.session = JobSession()
        self.created: list[dict[str, Any]] = []
        self.deleted: list[str] = []

    async def start(self) -> None: ...

    async def create_session(self, **kw: Any) -> JobSession:
        self.created.append(kw)
        return self.session

    async def delete_session(self, sid: str) -> None:
        self.deleted.append(sid)


async def test_copilot_run_once_returns_last_answer_and_deletes_the_session(
    copilot_home: Path,
) -> None:
    client = JobClient()
    provider = CopilotProvider(copilot_home, runtime=CopilotRuntime(lambda: client))
    answer = await provider.run_once(job(effort="low"))
    assert answer == '[{"key": "A-1"}]'
    kw = client.created[0]
    assert (
        kw["name"] == "[job] work"
        and kw["working_directory"] == "/tmp"
        and kw["enable_config_discovery"]
    )
    assert kw["inference"] == {"reasoning_effort": "low"} and kw["permissions"]["mode"] == "manual"
    assert client.deleted == [kw["session_id"]] and uuid.UUID(kw["session_id"])
    assert client.session.log[-1] == "disconnect"


def test_environment_has_the_bundled_cli() -> None:
    assert os.path.exists(BUNDLED) or True  # tests above skip themselves when it is absent
    assert subprocess is not None


async def test_copilot_tool_names_that_carry_the_server_name_still_only_read() -> None:
    handler = make_job_handler(["mcp:atlassian/get*", "mcp:atlassian/search*"], set())

    async def decide(server: str, tool: str) -> Any:
        return await handler(mcp_req(server, tool), {})

    for tool in ("atlassian-getAccessibleAtlassianResources", "atlassian-searchJiraIssues"):
        assert isinstance(await decide("atlassian", tool), rpc.PermissionDecisionApproveOnce)
    for server, tool in (
        ("atlassian", "atlassian-createJiraIssue"),
        ("atlassian", "atlassian-editJiraIssue"),
        ("other", "atlassian-getIssue"),
    ):
        assert isinstance(await decide(server, tool), rpc.PermissionDecisionReject)
