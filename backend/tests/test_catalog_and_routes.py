"""Catalogs for the pickers, and the control HTTP routes end to end (with a fake provider)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.frontmatter import read_markdown
from app.main import create_app
from app.providers.claude import ClaudeProvider
from app.providers.copilot import CopilotProvider
from app.providers.copilot.control import CopilotRuntime
from app.providers.copilot.models import REFRESH_S, ModelList
from tests.fakes import FakeProvider

H = {"X-Requested-With": "agent-ui"}
SID = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"


# --- catalogs ------------------------------------------------------------------------------------
def test_frontmatter_parsing_and_safety(tmp_path: Path) -> None:
    good = tmp_path / "a.md"
    good.write_text("---\nname: rev\ndescription: >-\n  Reviews\n  code\n---\nBody here\n")
    assert read_markdown(good) == ({"name": "rev", "description": "Reviews code"}, "Body here\n")
    bad = tmp_path / "b.md"
    bad.write_text("---\n: : [broken\n---\nstill body\n")
    assert read_markdown(bad)[0] == {}
    assert read_markdown(tmp_path / "missing.md") == ({}, "")
    evil = tmp_path / "c.md"
    evil.write_text("---\nx: !!python/object/apply:os.system ['echo hi']\n---\n")
    assert read_markdown(evil)[0] == {}  # safe_load refuses python tags


async def test_copilot_catalog_reads_agents_and_prompts(copilot_home: Path, tmp_path: Path) -> None:
    (copilot_home / "agents").mkdir()
    (copilot_home / "agents" / "mine.agent.md").write_text(
        "---\ndescription: My agent\nmodel: m1\n---\n"
    )
    project = tmp_path / "proj"
    (project / ".github" / "prompts").mkdir(parents=True)
    (project / ".github" / "prompts" / "fix.prompt.md").write_text(
        "---\nmode: reviewer\n---\nFix it.\n"
    )

    class Client:
        async def start(self) -> None: ...

        rpc = models_rpc(lambda: [SimpleNamespace(id="gpt-x", name="GPT X")])

    cat = await CopilotProvider(copilot_home, runtime=CopilotRuntime(Client)).catalog(str(project))
    assert {a["name"] for a in cat.agents} >= {"mine", "explore"}
    mine = next(a for a in cat.agents if a["name"] == "mine")
    assert (mine["description"], mine["model"], mine["source"]) == ("My agent", "m1", "user")
    (prompt,) = cat.prompts
    assert (prompt["name"], prompt["agent"], prompt["body"]) == (
        "fix",
        "reviewer",
        "Fix it.",
    )  # mode -> agent
    assert cat.models[0]["id"] == "gpt-x"


def models_rpc(models: Any) -> Any:
    """The client's ``rpc.models.list``, answering with whatever ``models()`` returns now."""

    async def listed(request: Any) -> Any:
        return SimpleNamespace(models=models())

    return SimpleNamespace(models=SimpleNamespace(list=listed))


async def test_disabled_models_are_hidden_and_the_list_is_read_again() -> None:
    offered = [
        {"id": "a", "policy": {"state": "enabled"}},
        {"id": "b", "policy": {"state": "disabled"}},
        {"id": "c"},
    ]

    class Client:
        rpc = models_rpc(lambda: offered)

        async def start(self) -> None: ...

    now = [0.0]
    models = ModelList(CopilotRuntime(Client), clock=lambda: now[0])
    assert [m["id"] for m in await models.get()] == ["a", "c"]
    offered[0] = {"id": "a", "policy": {"state": "disabled"}}  # switched off while running
    assert [m["id"] for m in await models.get()] == ["a", "c"]  # still the recent answer
    now[0] = REFRESH_S
    assert [m["id"] for m in await models.get()] == ["c"]


async def test_claude_catalog(claude_home: Path, tmp_path: Path) -> None:
    (claude_home / "agents").mkdir()
    (claude_home / "agents" / "explorer.md").write_text(
        "---\nname: explorer\ndescription: Looks around\n---\n"
    )
    (claude_home / "skills" / "pdf").mkdir(parents=True)
    (claude_home / "skills" / "pdf" / "SKILL.md").write_text(
        "---\nname: pdf\ndescription: PDFs\n---\n"
    )
    project = tmp_path / "proj"
    (project / ".claude" / "commands").mkdir(parents=True)
    (project / ".claude" / "commands" / "ship.md").write_text("Ship it\n")
    cat = await ClaudeProvider(claude_home).catalog(str(project))
    assert [m["id"] for m in cat.models] == ["opus", "sonnet", "haiku"]
    assert cat.agents[0]["name"] == "explorer"
    assert cat.skills[0] == {
        "name": "pdf",
        "command": "/pdf",
        "description": "PDFs",
        "invocable": True,
        "source": "user",
    }
    assert cat.prompts[0]["name"] == "ship" and cat.prompts[0]["source"] == "project"
    assert (await ClaudeProvider(claude_home).catalog("/no/such/dir")).prompts == []


# --- control routes -------------------------------------------------------------------------------
@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def client(fake: FakeProvider, tmp_path: Path) -> TestClient:
    app = create_app(
        {"fake": fake},
        frontend_dist=tmp_path / "none",
        data_dir=tmp_path / "data",
        run_indexer=False,
        ask_rules_path=tmp_path / "ask-rules.json",
    )
    return TestClient(app, base_url="http://127.0.0.1")


def base(sid: str = SID) -> str:
    return f"/api/control/sessions/fake/{sid}"


def test_every_control_post_needs_the_csrf_header(client: TestClient) -> None:
    for path in (base() + "/take-over", base() + "/send", base() + "/abort", base() + "/release"):
        assert client.post(path, json={"prompt": "x"}).status_code == 403
    assert client.post("/api/control/sessions", json={"provider": "fake"}).status_code == 403


def test_take_over_409_while_held_elsewhere_then_full_flow(
    client: TestClient, fake: FakeProvider
) -> None:
    fake.owner = "cli"
    r = client.post(base() + "/take-over", headers=H)
    assert r.status_code == 409 and "exit it there" in r.json()["detail"]
    fake.owner = None
    assert client.post(base() + "/take-over", headers=H).json() == {"id": SID}
    assert client.get("/api/control/sessions").json()[0]["id"] == SID
    assert client.post(base() + "/send", headers=H, json={"prompt": "hello"}).json() == {"ok": True}
    assert client.post(base() + "/send", headers=H, json={"prompt": " "}).status_code == 400
    mode = client.post(base() + "/permission-mode", headers=H, json={"mode": "allow-all"}).json()
    assert mode == {"mode": "allow-all", "approved_pending": 0}
    assert (
        client.post(
            base() + "/permission-mode", headers=H, json={"mode": "bypassPermissions"}
        ).status_code
        == 400
    )
    released = client.post(base() + "/release", headers=H).json()
    assert released["resume"] == f"fake --resume {SID}"
    assert client.post(base() + "/abort", headers=H).status_code == 404  # no longer held


def test_errors_are_detail_objects(client: TestClient) -> None:
    r = client.post("/api/control/sessions/nope/" + SID + "/take-over", headers=H)
    assert r.status_code == 404 and "detail" in r.json()
    assert client.post(base("bad!") + "/take-over", headers=H).status_code == 400
    assert (
        client.post(base() + "/permissions/x", headers=H, json={"decision": "allow"}).status_code
        == 404
    )
    assert client.get(base() + "/stream").status_code == 404
    assert client.get("/api/control/ask-rules").json()["rules"][0] == "shell(git push)"


def test_create_returns_id_and_validates(client: TestClient, tmp_path: Path) -> None:
    r = client.post(
        "/api/control/sessions", headers=H, json={"provider": "fake", "cwd": str(tmp_path)}
    )
    assert r.status_code == 200 and len(r.json()["id"]) == 36
    assert (
        client.post(
            "/api/control/sessions", headers=H, json={"provider": "fake", "cwd": "/nope/x"}
        ).status_code
        == 400
    )
    assert (
        client.post("/api/control/sessions", headers=H, json={"provider": "x"}).status_code == 404
    )


def test_catalog_route(client: TestClient) -> None:
    assert client.get("/api/control/catalog", params={"provider": "fake"}).json()["models"] == [
        {"id": "m1"}
    ]
    assert client.get("/api/control/catalog", params={"provider": "zzz"}).status_code == 404


async def test_permission_card_over_http_and_stream(fake: FakeProvider, tmp_path: Path) -> None:
    """A card appears on the stream and is answered through the HTTP route."""
    import asyncio

    from app.models import PermissionAsk

    app = create_app(
        {"fake": fake},
        frontend_dist=tmp_path / "none",
        data_dir=tmp_path / "data",
        run_indexer=False,
        ask_rules_path=tmp_path / "ask-rules.json",
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        assert (await http.post(base() + "/take-over")).status_code == 200
        manager = app.state.manager
        gate = manager.held[("fake", SID)].gate
        answer = asyncio.create_task(gate.ask(PermissionAsk(kind="shell", argument="git push")))
        for _ in range(100):
            if gate.pending:
                break
            await asyncio.sleep(0.01)
        rid = next(iter(gate.pending))
        r = await http.post(base() + f"/permissions/{rid}", json={"decision": "allow"})
        assert r.status_code == 200 and await answer == "allow"
        assert (
            await http.post(base() + f"/permissions/{rid}", json={"decision": "allow"})
        ).status_code == 404
        assert (
            await http.post(base() + f"/permissions/{rid}", json={"decision": "yes"})
        ).status_code in (400, 404)
        stream_task = asyncio.create_task(http.get(base() + "/stream"))
        await asyncio.sleep(0.1)
        await http.post(base() + "/release")
        stream = await asyncio.wait_for(stream_task, 5)
        events = [
            json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")
        ]
        assert events[0]["type"] == "snapshot" and events[-1]["type"] == "released"
