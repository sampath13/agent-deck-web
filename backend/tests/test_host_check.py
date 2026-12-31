"""Acceptance criterion 5: a Host other than localhost / 127.0.0.1 is rejected on every route."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.copilot import CopilotProvider
from tests.conftest import SID_EVENTS

GOOD_HOSTS = ["localhost", "localhost:8770", "127.0.0.1", "127.0.0.1:8770"]
BAD_HOSTS = [
    "evil.example",
    "127.0.0.1.evil.example",
    "localhost.evil.example",
    "0.0.0.0",
    "[::1]",
    "",
]


@pytest.fixture
def client(copilot_home: Path, tmp_path: Path) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>stub</html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    app = create_app(
        {"copilot": CopilotProvider(copilot_home)},
        frontend_dist=dist,
        data_dir=tmp_path / "data",
        run_indexer=False,
    )
    return TestClient(app, base_url="http://127.0.0.1")


PATHS = [
    "/api/health",
    "/api/providers",
    f"/api/sessions/copilot/{SID_EVENTS}",
    f"/api/sessions/copilot/{SID_EVENTS}/version",
    f"/api/sessions/copilot/{SID_EVENTS}/export.md",
    "/api/no-such-route",
    "/",
    "/assets/app.js",
    "/some/spa/route",
]


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("host", GOOD_HOSTS)
def test_loopback_hosts_allowed(client: TestClient, path: str, host: str) -> None:
    response = client.get(path, headers={"Host": host})
    assert response.status_code != 400, response.text
    if path != "/api/no-such-route":
        assert response.status_code == 200


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("host", BAD_HOSTS)
def test_foreign_hosts_rejected(client: TestClient, path: str, host: str) -> None:
    response = client.get(path, headers={"Host": host})
    assert response.status_code == 400


def test_unknown_api_path_is_404_not_index(client: TestClient) -> None:
    assert client.get("/api/no-such-route").status_code == 404


def test_static_path_traversal_does_not_escape(client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("nope")
    response = client.get("/..%2fsecret.txt")
    assert "nope" not in response.text
