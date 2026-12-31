"""One-form job setup: MCP detection, the generated job, and the routes. Synthetic configs only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.jobs.allow import mcp_allowed
from app.jobs.config import load_config, parse_config
from app.jobs.servers import ServerChoiceError, resolve_allow
from app.jobs.setup import DEFAULT_QUERIES, SetupError, build_job, validate
from app.jobs.view import build_view
from app.main import create_app
from app.mcp_detect import claude_servers, copilot_servers, detect_all
from app.providers.claude import ClaudeProvider
from app.providers.copilot import CopilotProvider

H = {"X-Requested-With": "agent-ui"}
SECRET = "sk-super-secret-token-value"


def claude_home(tmp: Path, config: dict[str, Any]) -> Path:
    home = tmp / ".claude"
    home.mkdir()
    (tmp / ".claude.json").write_text(json.dumps(config))  # the real file sits NEXT to ~/.claude
    return home


# --- detection --------------------------------
def test_claude_servers_user_level_and_per_project_with_atlassian_flagged(tmp_path: Path) -> None:
    home = claude_home(tmp_path, {
        "mcpServers": {
            "atlassian": {
                "type": "sse",
                "url": "https://mcp.example.test/v1/sse",
                "headers": {"Authorization": f"Bearer {SECRET}"},
            },
            "db": {"command": "npx", "args": ["db-mcp"], "env": {"TOKEN": SECRET}},
        },
        "projects": {"/work/app": {"mcpServers": {"jira-local": {"command": "jira-mcp"}}}},
    })  # fmt: skip
    servers = {s.name: s for s in claude_servers(home)}
    assert set(servers) == {"atlassian", "db", "jira-local"}
    assert servers["atlassian"].atlassian and servers["atlassian"].kind == "url"
    assert servers["jira-local"].atlassian and not servers["db"].atlassian
    assert servers["db"].kind == "command"


def test_detection_never_returns_commands_urls_or_secrets(tmp_path: Path) -> None:
    home = claude_home(
        tmp_path,
        {
            "mcpServers": {
                "atlassian": {"url": f"https://x.test/?key={SECRET}", "env": {"K": SECRET}}
            }
        },
    )
    dumped = json.dumps([s.as_dict() for s in claude_servers(home)])
    assert SECRET not in dumped and "https" not in dumped


def test_copilot_servers_and_the_atlassian_host_hint(tmp_path: Path) -> None:
    (tmp_path / "mcp-config.json").write_text(
        json.dumps({"mcpServers": {"tracker": {"url": "https://mcp.atlassian.com/v1/sse"}}})
    )
    (server,) = copilot_servers(tmp_path)
    assert server.provider == "copilot" and server.atlassian  # named by its host, not its label


def test_missing_or_broken_config_means_no_servers_not_a_crash(tmp_path: Path) -> None:
    assert claude_servers(tmp_path / ".claude") == [] and copilot_servers(tmp_path) == []
    (tmp_path / ".claude.json").write_text("{ nope")
    assert claude_servers(tmp_path / ".claude") == []


def test_config_dir_override_location_and_ordering(tmp_path: Path) -> None:
    home = tmp_path / "custom"
    home.mkdir()
    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"zzz": {"command": "x"}, "atlassian": {"command": "y"}}})
    )
    names = [s.name for s in detect_all({"claude": home, "fake": home})]
    assert names == ["atlassian", "zzz"]  # Atlassian first; unknown providers ignored


# --- the generated job --------------------------------
def test_generated_job_is_valid_and_uses_the_spec_grouping() -> None:
    config, prompt = build_job("claude", "atlassian", "haiku", "acme.atlassian.net")
    cfg = parse_config("work-items", config)
    assert (cfg.provider, cfg.model, cfg.max_parallel) == ("claude", "haiku", 2)
    assert [g["id"] for g in config["groups"]] == ["inflight", "todo", "done"]
    assert config["subgroup"]["stop_type"] == "Epic" and config["subgroup"]["hide_self"] is True
    assert [s["query"] for s in config["shards"]] == list(DEFAULT_QUERIES.values())
    assert config["ui"]["item_url"] == "https://acme.atlassian.net/browse/{{key}}"
    assert "read-only" in prompt and "JSON array" in prompt


def test_the_job_can_only_read(tmp_path: Path) -> None:
    config, _ = build_job("claude", "atlassian", "", "")
    allow = resolve_allow(parse_config("work-items", config), {})
    for tool in (
        "getJiraIssue",
        "searchJiraIssuesUsingJql",
        "getAccessibleAtlassianResources",
        "fetch",
    ):
        assert mcp_allowed(allow, "atlassian", tool), tool
    for tool in (
        "createJiraIssue",
        "editJiraIssue",
        "transitionJiraIssue",
        "addCommentToJiraIssue",
        "deleteX",
    ):
        assert not mcp_allowed(allow, "atlassian", tool), tool
    assert not mcp_allowed(allow, "other-server", "getJiraIssue")  # only the chosen server
    assert not any(pattern.endswith("/*") for pattern in allow)


def item(key: str, status: str, category: str) -> dict[str, str]:
    return {
        "key": key,
        "title": key,
        "status": status,
        "status_category": category,
        "updated": "2025-01-02",
    }


def test_status_categories_classify_without_guessing_status_names() -> None:
    config, _ = build_job("claude", "atlassian", "", "acme.atlassian.net")
    cfg = parse_config("work-items", config)
    items = [
        item("AB-1", "Code Review", "In Progress"),
        item("AB-2", "Weird Custom Status", "To Do"),
        item("AB-3", "Shipped", "Done"),
    ]  # fmt: skip
    view = build_view(
        cfg,
        {"fetched_at": 1.0, "took_seconds": 1.0, "items": items},
        {"running": False, "error": ""},
    )
    assert {i["key"]: i["group"] for i in view["items"]} == {
        "AB-1": "inflight",
        "AB-2": "todo",
        "AB-3": "done",
    }
    assert (
        view["items"][0]["url"] == "https://acme.atlassian.net/browse/AB-1"
        or "url" in view["items"][0]
    )


@pytest.mark.parametrize(
    ("server", "model", "site"),
    [
        ("bad server!", "m", ""),
        ("atlassian", "model with spaces", ""),
        ("atlassian", "m", "not a host!!"),
        ("", "m", ""),
    ],
)
def test_bad_values_are_refused_in_words(server: str, model: str, site: str) -> None:
    with pytest.raises(SetupError):
        validate(server, model, site)


def test_site_is_tidied() -> None:
    assert validate("a", "", "  HTTPS://Acme.Atlassian.net/  ")[2] == "acme.atlassian.net"


# --- the routes --------------------------------
def make_app(tmp_path: Path, with_servers: bool = True):  # type: ignore[no-untyped-def]
    home = claude_home(
        tmp_path,
        {"mcpServers": {"atlassian": {"url": "https://mcp.atlassian.com/v1/sse"}}}
        if with_servers
        else {},
    )
    copilot = tmp_path / "cp"
    copilot.mkdir()
    return create_app(
        {"claude": ClaudeProvider(home), "copilot": CopilotProvider(copilot)},
        frontend_dist=tmp_path / "none", data_dir=tmp_path / "data", run_indexer=False,
        ask_rules_path=tmp_path / "ask.json", job_config_dir=tmp_path / "jobs",
    )  # fmt: skip


async def test_setup_info_suggests_the_atlassian_server(tmp_path: Path) -> None:
    transport = httpx.ASGITransport(app=make_app(tmp_path))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        body = (await http.get("/api/control/jobs/setup")).json()
    assert body["has_job"] is False
    assert body["suggested"] == {
        "provider": "claude",
        "name": "atlassian",
        "kind": "url",
        "atlassian": True,
    }


async def test_creating_the_job_writes_files_that_load_and_then_cannot_be_overwritten(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        body = {
            "provider": "claude",
            "server": "atlassian",
            "model": "haiku",
            "site": "acme.atlassian.net",
        }
        r = await http.post("/api/control/jobs/setup", json=body)
        assert r.status_code == 200 and r.json() == {"name": "work-items"}
        assert load_config(tmp_path / "jobs", "work-items").model == "haiku"
        assert (tmp_path / "jobs" / "work-items.prompt.md").is_file()
        assert (
            await http.get("/api/control/jobs/work-items")
        ).status_code == 200  # the screen can load it now
        assert (await http.get("/api/control/jobs/setup")).json()["has_job"] is True
        assert (await http.post("/api/control/jobs/setup", json=body)).status_code == 409


async def test_setup_refuses_unknown_servers_bad_values_and_missing_csrf(tmp_path: Path) -> None:
    transport = httpx.ASGITransport(app=make_app(tmp_path))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        assert (
            await http.post(
                "/api/control/jobs/setup", json={"provider": "claude", "server": "nope"}
            )
        ).status_code == 400
        assert (
            await http.post("/api/control/jobs/setup", json={"provider": "x", "server": "a"})
        ).status_code == 404
        bad = await http.post(
            "/api/control/jobs/setup",
            json={"provider": "claude", "server": "atlassian", "site": "no good!!"},
        )
        assert bad.status_code == 400 and "yourcompany.atlassian.net" in bad.json()["detail"]
        assert not (tmp_path / "jobs" / "work-items.json").exists()  # nothing half-written
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1"
    ) as http:  # no CSRF header
        assert (
            await http.post(
                "/api/control/jobs/setup", json={"provider": "claude", "server": "atlassian"}
            )
        ).status_code == 403


# --- reset --------------------------------
async def test_reset_keeps_a_backup_clears_the_items_and_allows_setup_again(tmp_path: Path) -> None:
    transport = httpx.ASGITransport(app=make_app(tmp_path))
    body = {"provider": "claude", "server": "atlassian", "model": "haiku"}
    jobs, cache = tmp_path / "jobs", tmp_path / "data" / "cache" / "work-items.json"
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=H
    ) as http:
        await http.post("/api/control/jobs/setup", json=body)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text('{"fetched_at": 1, "items": []}')
        assert (await http.delete("/api/control/jobs/work-items")).status_code == 200
        assert (await http.get("/api/control/jobs")).json()["jobs"] == []
        assert not cache.exists()
        assert (jobs / "work-items.json.bak").is_file()
        assert (jobs / "work-items.prompt.md.bak").is_file()
        assert (await http.post("/api/control/jobs/setup", json=body)).status_code == 200


async def test_reset_works_on_a_broken_config_and_is_guarded(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    (tmp_path / "jobs").mkdir()
    broken = tmp_path / "jobs" / "work-items.json"
    broken.write_text("{ nope")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        assert (await http.delete("/api/control/jobs/work-items")).status_code == 403  # no CSRF
        assert broken.exists()
        assert (await http.delete("/api/control/jobs/other", headers=H)).status_code == 404
        assert (await http.delete("/api/control/jobs/work-items", headers=H)).status_code == 200
    assert not broken.exists()


# --- the server name differs between machines ------------------------------------------------
def portable_job(provider: str = "claude", **extra: str):  # type: ignore[no-untyped-def]
    config, _ = build_job(provider, "anything", "", "", pin=False)
    return parse_config("work-items", {**config, **extra})


def claude_with(tmp_path: Path, *names: str) -> dict[str, Any]:
    servers = {n: {"command": "x"} for n in names}
    return {"claude": ClaudeProvider(claude_home(tmp_path, {"mcpServers": servers}))}


def test_the_only_atlassian_server_is_used_whatever_it_is_called(tmp_path: Path) -> None:
    allow = resolve_allow(portable_job(), claude_with(tmp_path, "Atlassian-Prod", "db"))
    assert mcp_allowed(allow, "Atlassian-Prod", "getJiraIssue")
    assert not mcp_allowed(allow, "db", "getRows")


@pytest.mark.parametrize("names", [(), ("db",), ("jira-a", "jira-b")])
def test_no_obvious_server_stops_the_job_and_lists_what_was_found(
    tmp_path: Path, names: tuple[str, ...]
) -> None:
    with pytest.raises(ServerChoiceError) as caught:
        resolve_allow(portable_job(), claude_with(tmp_path, *names))
    assert all(name in str(caught.value) for name in names)


def test_a_named_server_wins_and_cannot_widen_the_list(tmp_path: Path) -> None:
    allow = resolve_allow(portable_job(server="tracker"), {})
    assert mcp_allowed(allow, "tracker", "getX")
    with pytest.raises(ServerChoiceError):
        resolve_allow(portable_job(server="*"), {})


def test_setup_writes_the_server_name_only_when_it_is_needed() -> None:
    assert "server" not in build_job("claude", "atlassian", "", "", pin=False)[0]
    assert build_job("claude", "db", "", "")[0]["server"] == "db"


# --- epics, sprint and links ------------------------------------------------------------------
def shown(items: list[dict[str, str]], site: str = "") -> dict[str, Any]:
    config, _ = build_job("claude", "atlassian", "", site)
    cached = {"fetched_at": 1.0, "took_seconds": 1.0, "items": items}
    status = {"running": False, "error": ""}
    return build_view(parse_config("work-items", config), cached, status)


def test_epics_are_headings_not_rows_with_or_without_their_type() -> None:
    child = {
        **item("AB-2", "To Do", "To Do"),
        "parent": "AB-1",
        "parent_type": "Epic",
        "parent_title": "Big",
    }
    childless = {**item("AB-3", "To Do", "To Do"), "type": "Epic"}
    view = shown([item("AB-1", "To Do", "To Do"), child, childless])
    assert [i["key"] for i in view["items"]] == ["AB-2"]
    assert [s["title"] for s in view["subgroups"]] == ["Big"]


def test_fetched_links_are_used_only_when_they_are_web_addresses() -> None:
    good = {**item("AB-1", "To Do", "To Do"), "url": "https://acme.atlassian.net/browse/AB-1"}
    bad = {**item("AB-2", "To Do", "To Do"), "url": "javascript:alert(1)"}
    links = {i["key"]: i.get("url") for i in shown([good, bad])["items"]}
    assert links == {"AB-1": "https://acme.atlassian.net/browse/AB-1", "AB-2": None}
    configured = shown([bad], site="other.atlassian.net")["items"][0]["url"]
    assert configured == "https://other.atlassian.net/browse/AB-2"


def test_the_job_asks_for_and_shows_the_sprint() -> None:
    config, prompt = build_job("claude", "atlassian", "", "")
    assert "sprint" in prompt and "url" in prompt and "issue type" in prompt
    assert "sprint" in [c["field"] for c in config["columns"]]
