"""Control of Claude Code sessions through the Claude Agent SDK (``ClaudeSDKClient``).

How protected operations are guaranteed to reach a human (spec 2A.5, proven by
``tests/test_claude_control.py`` against the real ``claude`` binary):

1. ``permission_mode`` is always ``"default"``. ``bypassPermissions`` is never set or accepted.
2. A ``PreToolUse`` hook (``on_failure="block"``) answers ``ask`` for every ask-list match. A hook
   runs BEFORE settings allow rules, so a user's own ``Bash(git push:*)`` allow rule cannot skip
   the card. If the hook itself fails, the call is blocked, not allowed.
3. ``can_use_tool`` shows the card (or auto-approves unprotected calls when Allow all is on).

The hook must answer immediately (hooks time out after 60 s by default), so it only decides
"ask or not"; the waiting happens in ``can_use_tool``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import Any, Literal

from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    ToolPermissionContext,
)

from app.errors import ControlError
from app.failure_text import describe_failure, redact, shorten
from app.models import PermissionAsk, SendOptions
from app.providers.base import PermissionGate

from .catalog import EFFORT_FIXED_REASON, TIER_FIXED_REASON

log = logging.getLogger(__name__)

_WRITE_TOOLS = {
    "Write": "file_path",
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
}
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def classify(
    tool_name: str, tool_input: dict[str, Any]
) -> tuple[Literal["shell", "write", "other"], str]:
    """Map a Claude tool call to the neutral (kind, argument) the ask list understands."""
    if tool_name == "Bash":
        return "shell", str(tool_input.get("command", ""))
    if tool_name in _WRITE_TOOLS:
        return "write", str(tool_input.get(_WRITE_TOOLS[tool_name], ""))
    return "other", tool_name


def build_options(
    *,
    cwd: str,
    gate: PermissionGate,
    resume: str | None = None,
    session_id: str | None = None,
    model: str = "",
    effort: str = "",
    env: dict[str, str] | None = None,
    cli_path: str | None = None,
) -> ClaudeAgentOptions:
    async def pre_tool_use(inp: Any, tool_use_id: str | None, ctx: Any) -> Any:
        kind, argument = classify(str(inp.get("tool_name", "")), inp.get("tool_input") or {})
        if gate.is_protected(kind, argument):
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "ask",
                    "permissionDecisionReason": "Protected operation: a person must approve it",
                }
            }
        return {}  # no opinion. (Returning None would count as a failure and block the call.)

    async def can_use_tool(
        tool_name: str, tool_input: dict[str, Any], ctx: ToolPermissionContext
    ) -> PermissionResultAllow | PermissionResultDeny:
        try:
            kind, argument = classify(tool_name, tool_input)
            offered = bool(ctx.suggestions)
            decision = await gate.ask(
                PermissionAsk(
                    kind=kind,
                    argument=argument,
                    intention=ctx.title or ctx.description or tool_name,
                    tool_call_id=ctx.tool_use_id or "",
                    session_option="Allow for this session" if offered else None,
                    detail=ctx.decision_reason or "",
                )
            )
        except Exception:  # noqa: BLE001 - fail closed: anything unexpected is a denial
            log.exception("permission handling failed; denying")
            return PermissionResultDeny(message="Denied: permission handling failed")
        if decision == "allow":
            return PermissionResultAllow()
        if decision == "allow-session":
            return PermissionResultAllow(updated_permissions=list(ctx.suggestions))
        return PermissionResultDeny(message="Denied by the user in the web UI")

    options = ClaudeAgentOptions(
        cwd=cwd,
        permission_mode="default",  # NEVER bypassPermissions
        can_use_tool=can_use_tool,
        hooks={
            "PreToolUse": [
                HookMatcher(matcher=None, hooks=[pre_tool_use], on_failure="block", timeout=30)
            ]
        },
        setting_sources=["user", "project", "local"],  # behave like the terminal CLI
        resume=resume,
        session_id=session_id,
        model=model or None,
        env=env or {},
    )
    if effort in EFFORTS:
        options.effort = effort  # type: ignore[assignment]
    if cli_path:
        options.cli_path = cli_path
    assert options.permission_mode == "default"
    return options


def turn_error(message: Any) -> str:
    """The reason a model turn failed, or "" if this message is not a failure.

    A failed turn (expired login, bad model, rate limit) is reported by the CLI as a message, not
    as an exception, so it has to be read here or it is silently lost.
    """
    if isinstance(message, ResultMessage) and message.is_error:
        detail = message.result or "; ".join(message.errors or []) or message.subtype
        status = f" (HTTP {message.api_error_status})" if message.api_error_status else ""
        return shorten(redact(f"The turn failed{status}: {detail}"))
    kind = getattr(message, "error", None)
    return f"The model reported an error: {kind}" if isinstance(kind, str) and kind else ""


def _refuse_fixed_settings(options: SendOptions) -> None:
    """Effort and context size cannot change on a running Claude session: say so, don't ignore."""
    if options.effort:
        raise ControlError(400, EFFORT_FIXED_REASON)
    if options.tier:
        raise ControlError(400, TIER_FIXED_REASON)


class ClaudeControlled:
    """A Claude session driven by this app. One turn at a time (no steering in v1)."""

    def __init__(
        self,
        sid: str,
        client: Any,
        gate: PermissionGate,
        title: str = "",
        name_transcript: Callable[[str, str], bool] = lambda sid, title: True,
    ) -> None:
        self.id = sid
        self._client = client
        self._gate = gate
        # The person's chosen name is written once the transcript exists (see _apply_title).
        self._title = title
        self._name_transcript = name_transcript
        self._drain: asyncio.Task[None] | None = None
        self._model = (
            ""  # last model this object switched to ("" = whatever the session started on)
        )

    @property
    def busy(self) -> bool:
        return self._drain is not None and not self._drain.done()

    async def send(self, prompt: str, options: SendOptions) -> None:
        if self.busy:
            raise ControlError(409, "a turn is already running; stop it or wait")
        _refuse_fixed_settings(options)
        await self._switch_model(options.model)
        await self._client.query(prompt)
        self._gate.emit({"event": "turn.start", "working": True})
        self._drain = asyncio.create_task(self._read_turn())

    async def _switch_model(self, model: str) -> None:
        """Apply a model choice before the turn starts; the SDK supports this mid-session."""
        if not model or model == self._model:
            return
        try:
            await self._client.set_model(model)
        except Exception as exc:  # noqa: BLE001 - report it; never claim the switch happened
            raise ControlError(502, f"could not switch to model {model!r}: {exc}") from exc
        self._model = model

    async def _read_turn(self) -> None:
        try:
            async for message in self._client.receive_response():
                self._apply_title()
                event: dict[str, Any] = {
                    "event": type(message).__name__,
                    "working": not isinstance(message, ResultMessage),
                }
                if reason := turn_error(message):
                    event["error"] = reason
                self._gate.emit(event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("claude turn failed")
            self._gate.emit({"event": "turn.error", "error": describe_failure(exc)})
        finally:
            self._apply_title()  # last chance this turn
            self._gate.emit({"event": "turn.end", "working": False})

    def _apply_title(self) -> None:
        """Try until it works: the CLI writes the transcript a moment after the first message."""
        if self._title and self._name_transcript(self.id, self._title):
            self._title = ""

    async def abort(self) -> None:
        await self._client.interrupt()

    async def set_mode(self, mode: str) -> None:
        """No-op: "Allow all" lives in the gate; the runtime always stays in ``default`` mode."""

    async def release(self) -> str:
        if self._drain is not None and not self._drain.done():
            self._drain.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._drain
        with contextlib.suppress(Exception):
            await self._client.disconnect()
        return f"claude --resume {self.id}"


ClientFactory = Callable[[ClaudeAgentOptions], Any]


def default_client_factory(options: ClaudeAgentOptions) -> Any:
    return ClaudeSDKClient(options)
