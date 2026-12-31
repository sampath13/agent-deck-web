"""Listing a server's tools and saving the chosen ones. Synthetic servers and fake clients only."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.jobs.tools import check_tool_names, describe, new_allow
from app.main import create_app
from app.mcp_tools import McpTool, McpToolsError, wait_connected
from app.providers.claude import ClaudeProvider
from app.providers.copilot import CopilotProvider
from app.providers.copilot.control import CopilotRuntime

H = {"X-Requested-With": "agent-ui"}


def rows(*tools: McpTool, allow: list[str] | None = None) -> dict[str, dict[str, Any]]:
    return {r["name"]: r for r in describe(list(tools), "atlassian", allow or [])}


def test_the_servers_own_marking_decides_when_it_gives_one() -> None:
    found = rows(McpTool("query", read_only=True), McpTool("getThing", read_only=False))
    assert found["query"]["read_only"] and not found["getThing"]["read_only"]


def test_without_marking_the_name_decides_and_destructive_never_counts() -> None:
    found = rows(
        McpTool("atlassian-getIssue"), McpTool("createIssue"), McpTool("getX", destructive=True)
    )
    assert found["getIssue"]["read_only"]  # the server prefix is dropped
    assert not found["createIssue"]["read_only"] and not found["getX"]["read_only"]


def test_names_that_could_widen_the_allow_list_are_refused() -> None:
    assert rows(McpTool("get*")) == {}
    for bad in ([], ["get*"], ["a/b"]):
        with pytest.raises(ValueError):
            check_tool_names(bad)


def test_saving_replaces_only_this_servers_entries() -> None:
    old = ["mcp:atlassian/Atlassian-*", "mcp:other/get*"]
    assert new_allow(old, "atlassian", "{{server}}", ["getIssue"]) == [
        "mcp:other/get*",
        "mcp:{{server}}/getIssue",
    ]


async def test_waiting_for_a_server_that_needs_sign_in_says_what_to_do() -> None:
    async def statuses() -> dict[str, tuple[str, str]]:
        return {"atlassian": ("needs-auth", "")}

    with pytest.raises(McpToolsError, match="/mcp auth"):
        await wait_connected("atlassian", statuses)


class ToolSession:
    def __init__(self) -> None:
        tool = SimpleNamespace(name="getIssue", description="Read", annotations=None)
        servers = [SimpleNamespace(name="atlassian", status="connected", error=None)]

        async def listed() -> Any:
            return SimpleNamespace(servers=servers)

        async def tools(request: Any) -> Any:
            assert request.server_name == "atlassian"
            return SimpleNamespace(tools=[tool])

        self.rpc = SimpleNamespace(mcp=SimpleNamespace(list=listed, list_tools=tools))

    async def disconnect(self) -> None: ...


class ToolClient:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def start(self) -> None: ...

    async def create_session(self, **kwargs: Any) -> ToolSession:
        return ToolSession()

    async def delete_session(self, sid: str) -> None:
        self.deleted.append(sid)


async def test_copilot_lists_tools_and_deletes_its_throwaway_session(tmp_path: Path) -> None:
    client = ToolClient()
    provider = CopilotProvider(tmp_path, runtime=CopilotRuntime(lambda: client))
    assert await provider.list_mcp_tools("atlassian", str(tmp_path)) == [
        McpTool("getIssue", "Read")
    ]
    assert len(client.deleted) == 1


class StatusClient:
    """Claude's client: no query is ever sent to list tools."""

    def __init__(self, options: Any) -> None:
        self.options = options

    async def connect(self) -> None: ...

    async def disconnect(self) -> None: ...

    async def get_mcp_status(self) -> dict[str, Any]:
        tool = {"name": "getIssue", "annotations": {"readOnly": True}}
        return {"mcpServers": [{"name": "atlassian", "status": "connected", "tools": [tool]}]}


async def test_claude_lists_tools(tmp_path: Path) -> None:
    provider = ClaudeProvider(tmp_path, client_factory=StatusClient)
    assert await provider.list_mcp_tools("atlassian", str(tmp_path)) == [
        McpTool("getIssue", read_only=True)
    ]


async def test_routes_list_create_recheck_and_save(tmp_path: Path) -> None:
    home = tmp_path / ".claude"
    home.mkdir()
    (tmp_path / ".claude.json").write_text(
        json.dumps({"mcpServers": {"atlassian": {"command": "x"}}})
    )
    jobs = tmp_path / "jobs"
    app = create_app(
        {"claude": ClaudeProvider(home, client_factory=StatusClient)},
        frontend_dist=tmp_path / "none", data_dir=tmp_path / "data", run_indexer=False,
        ask_rules_path=tmp_path / "ask.json", job_config_dir=jobs,
    )  # fmt: skip
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        server = {"provider": "claude", "server": "atlassian"}
        listed = await http.post("/api/control/jobs/tools", json=server)
        assert listed.json()["tools"][0]["name"] == "getIssue"
        unknown = {**server, "server": "nope"}
        assert (await http.post("/api/control/jobs/tools", json=unknown)).status_code == 400
        bad = await http.post("/api/control/jobs/setup", json={**server, "tools": ["*"]})
        assert bad.status_code == 400
        await http.post("/api/control/jobs/setup", json={**server, "tools": ["getIssue"]})
        written = json.loads((jobs / "work-items.json").read_text())
        assert written["allow"] == ["mcp:{{server}}/getIssue"]
        again = await http.post("/api/control/jobs/work-items/tools")
        assert again.json()["tools"][0]["allowed"] is True
        saved = await http.put(
            "/api/control/jobs/work-items/allow", json={"tools": ["getIssue", "getMore"]}
        )
        assert saved.status_code == 200
        assert len(json.loads((jobs / "work-items.json").read_text())["allow"]) == 2
        assert (jobs / "work-items.json.bak").is_file()
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        assert (await http.post("/api/control/jobs/tools", json=server)).status_code == 403
