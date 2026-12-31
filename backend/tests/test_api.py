from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.copilot import CopilotProvider
from app.registry import load_providers
from tests.conftest import SID_EVENTS


def make_client(home: Path, tmp_path: Path) -> TestClient:
    app = create_app(
        {"copilot": CopilotProvider(home)},
        frontend_dist=tmp_path / "no-dist",
        data_dir=tmp_path / "data",
        run_indexer=False,
    )
    return TestClient(app, base_url="http://127.0.0.1")


def test_session_detail(copilot_home: Path, tmp_path: Path) -> None:
    body = make_client(copilot_home, tmp_path).get(f"/api/sessions/copilot/{SID_EVENTS}").json()
    assert body["provider"] == "copilot"
    assert body["source"] == "events"
    assert body["session"] is None  # not indexed yet in this test
    assert body["status"]["owner"] is None
    assert body["thread"]["turns"][0]["user"] == "list the demo files"


def test_export_is_a_markdown_attachment(copilot_home: Path, tmp_path: Path) -> None:
    response = make_client(copilot_home, tmp_path).get(
        f"/api/sessions/copilot/{SID_EVENTS}/export.md"
    )
    assert response.headers["content-disposition"] == f'attachment; filename="{SID_EVENTS}.md"'
    assert "list the demo files" in response.text


def test_bad_input_and_unknown_provider(copilot_home: Path, tmp_path: Path) -> None:
    client = make_client(copilot_home, tmp_path)
    assert client.get("/api/sessions/copilot/not-a-valid-id!").status_code == 400
    assert client.get(f"/api/sessions/nope/{SID_EVENTS}").status_code == 404


def test_providers_listing(copilot_home: Path, tmp_path: Path) -> None:
    body = make_client(copilot_home, tmp_path).get("/api/providers").json()
    assert [p["id"] for p in body["providers"]] == ["copilot"]


def test_registry_skips_disabled_unknown_and_not_installed(tmp_path: Path) -> None:
    home = tmp_path / "copilot-home"
    home.mkdir()
    config = tmp_path / "providers.json"
    config.write_text(
        json.dumps(
            {
                "providers": {
                    "copilot": {"enabled": True, "home": str(home)},
                    "claude": {"enabled": True, "home": str(tmp_path / "no-such-folder")},
                    "off": {"enabled": False},
                    "x": {"enabled": True},
                }
            }
        )
    )
    started, skipped = load_providers(config)
    assert list(started) == ["copilot"]
    assert skipped == {
        "claude": "not installed",
        "off": "disabled",
        "x": "not implemented yet",
    }
    assert load_providers(tmp_path / "missing.json")[0] == {}


def test_session_detail_carries_the_title_so_the_header_is_not_a_guid(
    copilot_home: Path, tmp_path: Path
) -> None:
    client = make_client(copilot_home, tmp_path)
    client.app.state.indexer.run_once()  # type: ignore[attr-defined]
    meta = client.get(f"/api/sessions/copilot/{SID_EVENTS}").json()["session"]
    assert meta["title"] == "Demo session"
    assert (meta["repository"], meta["branch"], meta["cwd"]) == ("demo/repo", "main", "/work/demo")
    assert meta["updated_at"].endswith("Z")
