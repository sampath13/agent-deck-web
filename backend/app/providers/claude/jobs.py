"""Run a read-only job agent with Claude Code (spec 2A.7).

A job agent may use ONLY the MCP tools on its allow list. Three independent layers enforce that:
1. built-in tools are removed from the model's toolbox (``disallowed_tools``);
2. a ``PreToolUse`` hook denies anything not on the list, before any settings allow rule is read
   (``on_failure="block"``: a failing hook blocks);
3. ``can_use_tool`` denies it again if it ever gets that far.

``CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`` stops the session being saved (acceptance criterion 12).
"""

from __future__ import annotations

import logging
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    TextBlock,
    ToolPermissionContext,
)

from app.jobs.allow import claude_tool_allowed
from app.models import JobRun

from .control import EFFORTS, ClientFactory

log = logging.getLogger(__name__)

JOB_ENV = {"CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1"}
BUILTIN_TOOLS = [
    "Bash", "BashOutput", "KillShell", "Edit", "MultiEdit", "Write", "NotebookEdit", "Read",
    "Glob", "Grep", "WebFetch", "WebSearch", "Task", "Agent", "TodoWrite", "SlashCommand",
]  # fmt: skip


def _allowed(job: JobRun, tool_name: str) -> bool:
    if claude_tool_allowed(job.allow, tool_name):
        return True
    if tool_name.startswith("mcp__"):
        job.refused.add(tool_name.removeprefix("mcp__").replace("__", "/", 1))
    return False


def build_job_options(job: JobRun, env: dict[str, str], cli_path: str | None) -> ClaudeAgentOptions:
    async def pre_tool_use(inp: Any, tool_use_id: str | None, ctx: Any) -> Any:
        if _allowed(job, str(inp.get("tool_name", ""))):
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": "Not on this job's allow list",
            }
        }

    async def can_use_tool(
        name: str, tool_input: dict[str, Any], ctx: ToolPermissionContext
    ) -> PermissionResultAllow | PermissionResultDeny:
        if _allowed(job, name):
            return PermissionResultAllow()
        return PermissionResultDeny(message="Not on this job's allow list")

    options = ClaudeAgentOptions(
        cwd=job.cwd,
        permission_mode="default",  # never bypassPermissions
        can_use_tool=can_use_tool,
        hooks={
            "PreToolUse": [
                HookMatcher(matcher=None, hooks=[pre_tool_use], on_failure="block", timeout=30)
            ]
        },
        disallowed_tools=list(BUILTIN_TOOLS),
        setting_sources=["user", "project", "local"],  # the user's signed-in MCP servers load
        model=job.model or None,
        env={**env, **JOB_ENV},
    )
    if job.effort in EFFORTS:
        options.effort = job.effort  # type: ignore[assignment]
    if cli_path:
        options.cli_path = cli_path
    return options


async def run_job(
    job: JobRun, factory: ClientFactory, env: dict[str, str], cli_path: str | None
) -> str:
    """Send the prompt, return the agent's final answer. The caller applies the timeout."""
    client = factory(build_job_options(job, env, cli_path))
    await client.connect()
    last_text, result = "", None
    try:
        await client.query(job.prompt)
        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                text = "".join(b.text for b in message.content if isinstance(b, TextBlock))
                last_text = text or last_text
            elif isinstance(message, ResultMessage):
                if message.is_error:
                    raise RuntimeError("the job agent reported an error")
                result = message.result
    finally:
        await client.disconnect()
    return result or last_text
