"""Milestone 3 acceptance: criteria 9 (one list and search over both) and 11 (one missing)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import SID_C1, SID_EVENTS


def write_config(tmp_path: Path, copilot: Path, claude: Path) -> Path:
    config = tmp_path / "providers.json"
    config.write_text(
        json.dumps(
            {
                "providers": {
                    "copilot": {"enabled": True, "home": str(copilot)},
                    "claude": {"enabled": True, "home": str(claude)},
                }
            }
        )
    )
    return config


def make_client(tmp_path: Path, config: Path) -> TestClient:
    app = create_app(
        config_path=config,
        frontend_dist=tmp_path / "no-dist",
        data_dir=tmp_path / "data",
        run_indexer=False,
    )
    app.state.indexer.run_once()
    return TestClient(app, base_url="http://127.0.0.1")


def test_one_list_and_one_search_return_both_providers_labelled(
    tmp_path: Path, copilot_home: Path, claude_home: Path
) -> None:
    client = make_client(tmp_path, write_config(tmp_path, copilot_home, claude_home))
    items = client.get("/api/sessions").json()["items"]
    assert {(i["provider"], i["id"]) for i in items} >= {
        ("copilot", SID_EVENTS),
        ("claude", SID_C1),
    }
    # "demo" appears in a Copilot prompt and in the Claude prompt: one search, both labelled.
    hits = client.get("/api/sessions", params={"q": "demo"}).json()["items"]
    assert {i["provider"] for i in hits} == {"copilot", "claude"}
    assert all(i["snippet"] for i in hits)
    only_claude = client.get("/api/sessions", params={"provider": "claude"}).json()["items"]
    assert {i["provider"] for i in only_claude} == {"claude"}


def test_claude_thread_and_pin_routes_work(
    tmp_path: Path, copilot_home: Path, claude_home: Path
) -> None:
    client = make_client(tmp_path, write_config(tmp_path, copilot_home, claude_home))
    body = client.get(f"/api/sessions/claude/{SID_C1}").json()
    assert body["provider"] == "claude" and body["thread"]["turns"][0]["user"].startswith("Find")
    pin = client.post(
        f"/api/control/sessions/claude/{SID_C1}/pin",
        json={"pinned": True},
        headers={"X-Requested-With": "agent-ui"},
    )
    assert pin.status_code == 200
    assert client.get("/api/sessions").json()["items"][0]["id"] == SID_C1
    assert client.get(f"/api/sessions/claude/{SID_C1}/export.md").status_code == 200


def test_with_claude_not_installed_copilot_still_works(tmp_path: Path, copilot_home: Path) -> None:
    client = make_client(tmp_path, write_config(tmp_path, copilot_home, tmp_path / "absent"))
    providers = client.get("/api/providers").json()
    assert [p["id"] for p in providers["providers"]] == ["copilot"]
    assert providers["skipped"] == {"claude": "not installed"}
    assert [i["id"] for i in client.get("/api/sessions").json()["items"]]  # list is non-empty


def test_with_copilot_not_installed_claude_still_works(tmp_path: Path, claude_home: Path) -> None:
    client = make_client(tmp_path, write_config(tmp_path, tmp_path / "absent", claude_home))
    providers = client.get("/api/providers").json()
    assert [p["id"] for p in providers["providers"]] == ["claude"]
    assert providers["skipped"] == {"copilot": "not installed"}
    assert {i["provider"] for i in client.get("/api/sessions").json()["items"]} == {"claude"}
    assert client.get(f"/api/sessions/copilot/{SID_EVENTS}").status_code == 404
