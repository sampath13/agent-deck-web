"""The per-session permission gate: card or auto-approve, and the pending cards.

Rules: ask-list matches and managed/sandbox-bypass requests ALWAYS become a card; "Allow all"
only auto-approves the rest. A protected card never offers "allow for session".
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import Any

from app.errors import ControlError
from app.events import EventBus
from app.models import Decision, PermissionAsk
from app.perms import AskPolicy

MODES = ("manual", "allow-all")
_TURN_STARTS = ("ui.sent", "turn.start")


@dataclass(slots=True)
class _Pending:
    future: asyncio.Future[Decision]
    ask: PermissionAsk
    protected: bool
    card: dict[str, Any]


class SessionGate:
    """Per-session permission gate: decides card vs auto-approve, tracks pending cards."""

    def __init__(self, policy: AskPolicy, bus: EventBus) -> None:
        self._policy = policy
        self.bus = bus
        self.mode = "manual"
        self.auto = 0
        self.working = False
        self.error = ""  # why the last turn or start failed; cleared when the next turn begins
        self.pending: dict[str, _Pending] = {}

    # -- PermissionGate contract ------------------------------------------------------------
    def is_protected(self, kind: str, argument: str) -> bool:
        return self._policy.decide(kind, argument) == "ask"

    async def ask(self, ask: PermissionAsk) -> Decision:
        protected = (
            self.is_protected(ask.kind, ask.argument)
            or ask.managed_approval_required
            or ask.sandbox_bypass
        )
        if not protected and self.mode == "allow-all":
            self.auto += 1
            self.bus.publish({"type": "permission.auto", "count": self.auto})
            return "allow"
        rid = uuid.uuid4().hex[:12]
        card = {
            "id": rid,
            "kind": ask.kind,
            "command": ask.argument,
            "intention": ask.intention,
            "tool_call_id": ask.tool_call_id,
            # A protected card never offers "allow for session".
            "session_option": None if protected else ask.session_option,
            "protected": protected,
            "sandbox_bypass": ask.sandbox_bypass,
            "detail": ask.detail,
        }
        future: asyncio.Future[Decision] = asyncio.get_running_loop().create_future()
        self.pending[rid] = _Pending(future, ask, protected, card)
        self.bus.publish({"type": "permission.request", **card})
        try:
            decision = await future
        finally:
            self.pending.pop(rid, None)
            self.bus.publish({"type": "permission.resolved", "id": rid})
        if decision == "allow-session" and card["session_option"] is None:
            return "allow"  # not offered, so it cannot be granted
        return decision

    def emit(self, event: dict[str, Any]) -> None:
        if "working" in event:
            self.working = bool(event["working"])
        if event.get("error"):
            self.error = str(event["error"])
        elif event.get("event") in _TURN_STARTS:
            self.error = ""
        self.bus.publish({"type": "event", **event})

    # -- UI actions ------------------------------------------------------------------------
    def resolve(self, rid: str, decision: Decision) -> bool:
        item = self.pending.get(rid)
        if item is None or item.future.done():
            return False
        item.future.set_result(decision)
        return True

    def reject_all(self) -> None:
        for item in list(self.pending.values()):
            if not item.future.done():
                item.future.set_result("deny")

    def set_mode(self, mode: str) -> int:
        """Switch mode. Switching to Allow all approves pending non-protected cards."""
        if mode not in MODES:
            raise ControlError(400, f"mode must be one of {MODES}")
        self.mode = mode
        self.auto = 0
        approved = 0
        if mode == "allow-all":
            for item in list(self.pending.values()):
                if not item.protected and not item.future.done():
                    item.future.set_result("allow")
                    approved += 1
        self.bus.publish({"type": "permission.mode", "mode": mode})
        return approved

    def snapshot(self) -> dict[str, Any]:
        return {
            "type": "snapshot",
            "working": self.working,
            "mode": self.mode,
            "auto": self.auto,
            "error": self.error,
            "pending": [p.card for p in self.pending.values()],
        }
