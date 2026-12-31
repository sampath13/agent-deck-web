"""The models Copilot offers now: disabled ones left out, and re-read so a change shows up.

``CopilotClient.list_models`` keeps its first answer for as long as the client lives, which for this
server is days. So the server-scoped RPC is asked directly, and its answer kept only briefly.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from .control import CopilotRuntime

REFRESH_S = 60.0


def _model_dict(model: Any) -> dict[str, Any]:
    """Best-effort plain dict of an SDK model object (``id`` and ``name`` are what the UI needs)."""
    if isinstance(model, dict):
        return model
    dump = getattr(model, "to_dict", None)
    data = dump() if callable(dump) else {}
    return {"id": getattr(model, "id", ""), "name": getattr(model, "name", ""), **data}


def _enabled(model: dict[str, Any]) -> bool:
    policy = model.get("policy")
    return not (isinstance(policy, dict) and policy.get("state") == "disabled")


class ModelList:
    def __init__(
        self, runtime: CopilotRuntime, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._runtime = runtime
        self._clock = clock
        self._models: list[dict[str, Any]] = []
        self._read_at: float | None = None

    async def get(self) -> list[dict[str, Any]]:
        now = self._clock()
        if self._read_at is None or now - self._read_at >= REFRESH_S:
            from copilot import rpc  # lazy, like the other SDK imports

            client = await self._runtime.client()
            found = (await client.rpc.models.list(rpc.ModelsListRequest())).models
            self._models = [m for m in map(_model_dict, found) if _enabled(m)]
            self._read_at = now
        return self._models
