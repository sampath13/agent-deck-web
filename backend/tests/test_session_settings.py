"""Per-message settings (model, effort, context size): what each provider applies, and says.

Fakes only: no model call, no Copilot runtime. The Claude facts these tests pin down (``set_model``
exists, nothing changes effort or context size mid-session) were checked in the installed SDK.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from copilot import rpc

from app.errors import ControlError
from app.events import EventBus
from app.gate import SessionGate
from app.models import SendOptions
from app.perms import AskPolicy
from app.providers.claude import ClaudeProvider
from app.providers.claude.control import ClaudeControlled
from app.providers.copilot import CopilotProvider
from app.providers.copilot.catalog import normalize_model
from app.providers.copilot.control import CopilotControlled, CopilotRuntime


@pytest.fixture
def gate() -> SessionGate:
    return SessionGate(AskPolicy.defaults(), EventBus())


# --- Claude --------------------------------------------------------------------------------------
class FakeClaudeClient:
    def __init__(self, fail_model: bool = False) -> None:
        self.models: list[str] = []
        self.prompts: list[str] = []
        self.fail_model = fail_model

    async def set_model(self, model: str | None = None) -> None:
        if self.fail_model:
            raise RuntimeError("unknown model")
        self.models.append(str(model))

    async def query(self, prompt: str) -> None:
        self.prompts.append(prompt)

    async def receive_response(self) -> Any:
        return
        yield  # an empty async generator: the turn ends at once

    async def disconnect(self) -> None: ...


async def test_claude_applies_the_model_once_and_only_when_it_changes(gate: SessionGate) -> None:
    client = FakeClaudeClient()
    session = ClaudeControlled("s", client, gate)
    await session.send("a", SendOptions(model="opus"))
    await session.release()
    await session.send("b", SendOptions(model="opus"))
    await session.release()
    await session.send("c", SendOptions())  # Default: send nothing
    await session.release()
    await session.send("d", SendOptions(model="haiku"))
    assert client.models == ["opus", "haiku"]
    assert client.prompts == ["a", "b", "c", "d"]


@pytest.mark.parametrize("options", [SendOptions(effort="high"), SendOptions(tier="long_context")])
async def test_claude_refuses_effort_and_context_size_instead_of_ignoring(
    gate: SessionGate, options: SendOptions
) -> None:
    client = FakeClaudeClient()
    with pytest.raises(ControlError) as err:
        await ClaudeControlled("s", client, gate).send("x", options)
    assert err.value.status == 400 and "session starts" in err.value.detail
    assert client.prompts == [] and client.models == []  # nothing half-applied


async def test_claude_failed_model_switch_is_a_502_and_sends_nothing(gate: SessionGate) -> None:
    client = FakeClaudeClient(fail_model=True)
    with pytest.raises(ControlError) as err:
        await ClaudeControlled("s", client, gate).send("x", SendOptions(model="nope"))
    assert err.value.status == 502 and "nope" in err.value.detail
    assert client.prompts == []


async def test_claude_catalog_says_only_the_model_can_change(claude_home: Path) -> None:
    cat = await ClaudeProvider(claude_home).catalog("")
    assert cat.settings["model"] == {"changeable": True, "reason": ""}
    for key in ("effort", "tier"):
        assert cat.settings[key]["changeable"] is False and cat.settings[key]["reason"]
    assert all(m["tiers"] == [] and "high" in m["efforts"] for m in cat.models)


# --- Copilot -------------------------------------------------------------------------------------
class FakeCopilotSession:
    def __init__(self, current: str = "gpt-now", status: str | None = None) -> None:
        self.log: list[tuple[str, Any]] = []
        self.status = status
        model = SimpleNamespace(get_current=self._current(current))
        agent = SimpleNamespace(select=self._rec("agent.select"))
        history = SimpleNamespace(compact=self._rec("compact"))
        self.rpc = SimpleNamespace(model=model, agent=agent, history=history)

    def _current(self, model_id: str) -> Any:
        async def get_current() -> Any:
            return SimpleNamespace(model_id=model_id)

        return get_current

    def _rec(self, name: str) -> Any:
        async def call(*args: Any, **kw: Any) -> None:
            self.log.append((name, args or kw))

        return call

    def on(self, handler: Any) -> None: ...

    async def send(self, prompt: str, **kw: Any) -> str:
        self.log.append(("send", prompt))
        return "req"

    async def switch_model(self, model: str, **kw: Any) -> Any:
        self.log.append(("switch_model", (model, kw)))
        return SimpleNamespace(status=self.status, message="needs compaction first")


async def test_copilot_effort_only_applies_to_the_current_model(gate: SessionGate) -> None:
    session = FakeCopilotSession(current="gpt-now")
    await CopilotControlled("s", session, gate).send("hi", SendOptions(effort="high"))
    assert ("switch_model", ("gpt-now", {"reasoning_effort": "high", "context_tier": None})) in (
        session.log
    )


async def test_copilot_context_size_and_model_go_to_switch_model(gate: SessionGate) -> None:
    session = FakeCopilotSession()
    await CopilotControlled("s", session, gate).send(
        "hi", SendOptions(model="big", effort="low", tier="long_context")
    )
    assert session.log[0] == (
        "switch_model",
        ("big", {"reasoning_effort": "low", "context_tier": "long_context"}),
    )
    assert not any(name == "model.get_current" for name, _ in session.log)


async def test_copilot_confirmation_required_is_a_409_and_changes_nothing(
    gate: SessionGate,
) -> None:
    session = FakeCopilotSession(status="confirmation_required")
    controlled = CopilotControlled("s", session, gate)
    with pytest.raises(ControlError) as err:
        await controlled.send("hi", SendOptions(model="big"))
    assert err.value.status == 409 and err.value.detail.startswith("NEEDS_COMPACTION:")
    assert [n for n, _ in session.log] == ["switch_model"]  # the prompt was not sent
    session.status = None  # the person agrees to compact, and the retry goes through
    await controlled.send("again", SendOptions(model="big", compact=True))
    assert [n for n, _ in session.log][1] == "compact"


async def test_copilot_agent_is_selected_with_a_request_object(gate: SessionGate) -> None:
    session = FakeCopilotSession()
    await CopilotControlled("s", session, gate).send("hi", SendOptions(agent="reviewer"))
    (_, args) = next(entry for entry in session.log if entry[0] == "agent.select")
    assert args == (rpc.AgentSelectRequest(name="reviewer"),)


def test_normalize_model_reads_the_sdk_camel_case_keys() -> None:
    model = normalize_model(
        {
            "id": "m",
            "name": "M",
            "supportedReasoningEfforts": ["low", "high"],
            "supportedContextTiers": ["default", "long_context"],
        }
    )
    assert model["efforts"] == ["low", "high"]
    assert model["tiers"] == [
        {"id": "default", "name": "Standard"},
        {"id": "long_context", "name": "Long context"},
    ]
    assert normalize_model({"id": "plain"})["efforts"] == []  # backward compatible


async def test_copilot_catalog_lists_efforts_tiers_and_all_settings_changeable(
    copilot_home: Path,
) -> None:
    class Client:
        async def start(self) -> None: ...

        def __init__(self) -> None:
            async def listed(request: Any) -> Any:
                model = {"id": "m", "name": "M", "supportedContextTiers": ["long_context"]}
                return SimpleNamespace(models=[model])

            self.rpc = SimpleNamespace(models=SimpleNamespace(list=listed))

    cat = await CopilotProvider(copilot_home, runtime=CopilotRuntime(Client)).catalog("")
    assert cat.models[0]["tiers"] == [{"id": "long_context", "name": "Long context"}]
    assert all(cat.settings[k]["changeable"] for k in ("model", "effort", "tier"))
