"""Control of Copilot sessions through the Copilot SDK (``microsoft-copilot-sdk`` 2.x).

Permissions: the runtime stays in ``manual`` mode and every request is sent to our handler, which
reports it to the core gate and obeys the answer. "Allow all" therefore lives in the gate, not the
runtime, so nothing carries over to a terminal (spec 4.5). Anything unexpected is rejected.

NOT yet verified against a real Copilot runtime (none is installed here): the session lifecycle,
``rpc.agent.select``, ``rpc.history.compact`` and ``permission_mode_result`` calls follow the
SDK 2.0.16 signatures and are covered by tests with fake SDK objects only.
"""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.errors import ControlError
from app.models import PermissionAsk, SendOptions
from app.providers.base import PermissionGate

log = logging.getLogger(__name__)

_PROMPT_START_EVENTS = {
    "AssistantTurnStartData",
    "AssistantMessageData",
    "ToolExecutionStartData",
    "UserMessageData",
}


def find_cli() -> str | None:
    """The ``copilot`` executable: ``COPILOT_CLI_PATH``, then PATH, then common npm prefixes."""
    override = os.environ.get("COPILOT_CLI_PATH")
    if override and Path(override).is_file():
        return override
    found = shutil.which("copilot")
    if found:
        return found
    for prefix in ("/opt/homebrew", "/usr/local", str(Path.home() / ".npm-global")):
        candidate = Path(prefix) / "bin" / "copilot"
        if candidate.is_file():
            return str(candidate)
    return None


class CopilotRuntime:
    """Starts the SDK client lazily (the first control action), once, and shares it."""

    def __init__(self, client_factory: Callable[[], Any] | None = None) -> None:
        self._factory = client_factory
        self._client: Any = None

    async def client(self) -> Any:
        if self._client is None:
            if self._factory is not None:
                client = self._factory()
            else:
                from copilot import CopilotClient, RuntimeConnection

                os.environ.setdefault("COPILOT_SDK_DEFAULT_CONNECTION", "stdio")
                connection = RuntimeConnection.for_spawned_stdio(path=find_cli())
                client = CopilotClient(mode="coding-agent", runtime=connection)
            await client.start()
            self._client = client
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            client, self._client = self._client, None
            await client.stop()


def _session_approval(request: Any) -> tuple[str | None, Any]:
    """Return (label, approval object) if the runtime lets this request be allowed for the session.

    The approval object is built lazily from SDK classes so tests can run without a runtime.
    """
    from copilot import rpc

    kind = str(getattr(request, "kind", ""))
    kind = getattr(getattr(request, "kind", None), "value", kind)
    if kind == "shell" and getattr(request, "can_offer_session_approval", False):
        ids = [c.identifier for c in (getattr(request, "commands", None) or []) if c.identifier]
        if ids:
            return (
                f"Allow {', '.join(ids)} for this session",
                rpc.PermissionDecisionApproveForSessionApprovalCommands(command_identifiers=ids),
            )
    if kind == "write" and getattr(request, "can_offer_session_approval", False):
        return (
            "Allow edits for this session",
            rpc.PermissionDecisionApproveForSessionApprovalWrite(),
        )
    if kind == "mcp" and getattr(request, "server_name", None):
        server, tool = request.server_name, getattr(request, "tool_name", None)
        return (
            f"Allow {server} for this session",
            rpc.PermissionDecisionApproveForSessionApprovalMCP(server_name=server, tool_name=tool),
        )
    return None, None


def _common(request: Any) -> dict[str, Any]:
    """Fields every request kind shares."""
    return {
        "intention": str(getattr(request, "intention", "") or ""),
        "tool_call_id": str(getattr(request, "tool_call_id", "") or ""),
        "managed_approval_required": bool(getattr(request, "managed_approval_required", False)),
        "sandbox_bypass": bool(getattr(request, "request_sandbox_bypass", False)),
    }


def _shell_ask(r: Any, label: str | None) -> PermissionAsk:
    return PermissionAsk(
        "shell",
        str(r.full_command_text),
        session_option=label,
        detail=str(getattr(r, "warning", "") or ""),
        **_common(r),
    )


def _write_ask(r: Any, label: str | None) -> PermissionAsk:
    return PermissionAsk(
        "write",
        str(r.file_name),
        session_option=label,
        detail=str(getattr(r, "diff", "") or "")[:4000],
        **_common(r),
    )


def _other_ask(describe: Callable[[Any], str]) -> Callable[[Any, str | None], PermissionAsk]:
    def build(r: Any, label: str | None) -> PermissionAsk:
        common = _common(r)
        if getattr(r, "tool_title", None):
            common["intention"] = str(r.tool_title)
        return PermissionAsk("other", describe(r), session_option=label, **common)

    return build


# One builder per request kind (strategy pattern): adding a kind means adding one entry here.
_ASK_BUILDERS: dict[str, Callable[[Any, str | None], PermissionAsk]] = {
    "shell": _shell_ask,
    "write": _write_ask,
    "read": _other_ask(lambda r: f"read {r.path}"),
    "mcp": _other_ask(lambda r: f"{r.server_name}/{r.tool_name}"),
    "url": _other_ask(lambda r: f"fetch {r.url}"),
}


def to_ask(request: Any) -> PermissionAsk:
    """Translate an SDK ``PermissionRequest*`` into the neutral ask."""
    kind = str(getattr(getattr(request, "kind", None), "value", getattr(request, "kind", "")))
    label, _ = _session_approval(request)
    build = _ASK_BUILDERS.get(kind, _other_ask(lambda r: kind or "request"))
    return build(request, label)


def make_permission_handler(gate: PermissionGate) -> Callable[[Any, Any], Any]:
    """Build the ``permissions.on_request`` callback for a session."""

    async def on_request(request: Any, invocation: Any) -> Any:
        from copilot import rpc

        try:
            ask = to_ask(request)
            decision = await gate.ask(ask)
            if decision == "allow":
                return rpc.PermissionDecisionApproveOnce()
            if decision == "allow-session":
                _, approval = _session_approval(request)
                if approval is not None:
                    return rpc.PermissionDecisionApproveForSession(approval=approval)
                return rpc.PermissionDecisionApproveOnce()
        except Exception:  # noqa: BLE001 - fail closed
            log.exception("permission handling failed; rejecting")
            return rpc.PermissionDecisionReject(feedback="Rejected: permission handling failed")
        return rpc.PermissionDecisionReject(feedback="Denied by the user in the web UI")

    return on_request


class CopilotControlled:
    def __init__(self, sid: str, session: Any, gate: PermissionGate) -> None:
        self.id = sid
        self._session = session
        self._gate = gate
        self._model_state: tuple[str, str, str] = ("", "", "")
        session.on(self._on_event)

    def _on_event(self, event: Any) -> None:
        name = type(getattr(event, "data", None)).__name__
        working: bool | None = None
        if name == "SessionIdleData":
            working = False
        elif name in _PROMPT_START_EVENTS:
            working = True
        payload: dict[str, Any] = {"event": name, "agent_id": getattr(event, "agent_id", None)}
        if working is not None:
            payload["working"] = working
        self._gate.emit(payload)

    async def send(self, prompt: str, options: SendOptions) -> None:
        if options.steer:
            # Into the running turn as it is: switching model or agent mid-turn would disturb it,
            # so those choices wait for the next ordinary message.
            await self._session.send(prompt, mode="immediate")
            return
        wanted = (options.model, options.effort, options.tier)
        if any(wanted) and wanted != self._model_state:
            await self._switch_model(options)
            self._model_state = wanted
        if options.agent:
            from copilot import rpc  # lazy, like the other SDK imports: no runtime needed to import

            # The SDK takes a request object, not keyword arguments.
            await self._session.rpc.agent.select(rpc.AgentSelectRequest(name=options.agent))
        await self._session.send(prompt, mode=None)

    async def _model_to_use(self, options: SendOptions) -> str:
        """``switch_model`` always needs a model id, so an effort or context-size choice made
        with the model left on "Default" is applied to the session's current model."""
        if options.model:
            return options.model
        current = await self._session.rpc.model.get_current()
        model_id = str(getattr(current, "model_id", "") or "")
        if not model_id:
            raise ControlError(409, "could not tell which model the session uses; pick a model")
        return model_id

    async def _switch_model(self, options: SendOptions) -> None:
        if options.compact:
            await self._session.rpc.history.compact()
        model = await self._model_to_use(options)
        try:
            result = await self._session.switch_model(
                model,
                reasoning_effort=options.effort or None,
                context_tier=options.tier or None,
            )
        except Exception as exc:
            if "compact" in str(exc).lower() and not options.compact:
                raise ControlError(409, f"NEEDS_COMPACTION:{exc}") from exc
            raise
        # The runtime reports "needs compaction" as a result, not an error: nothing was changed.
        if getattr(result, "status", None) == "confirmation_required":
            message = str(getattr(result, "message", "") or "the conversation must be compacted")
            prefix = "NEEDS_COMPACTION:" if not options.compact else "switch refused: "
            raise ControlError(409, f"{prefix}{message}")

    async def abort(self) -> None:
        await self._session.abort()

    async def set_mode(self, mode: str) -> None:
        """No-op: "Allow all" lives in the gate; the runtime always stays in ``manual`` mode."""

    async def release(self) -> str:
        try:
            await self._session.disconnect()
        finally:
            self._gate.emit({"event": "released", "working": False})
        return f"copilot --resume {self.id}"
