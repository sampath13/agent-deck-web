"""The "global folders" setting: where pickers read skills, agents and prompts from."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.catalog_homes import CatalogHomeAware, CatalogHomes
from app.main import create_app
from app.providers.claude import ClaudeProvider
from app.providers.copilot import CopilotProvider
from tests.fakes import FakeProvider

H = {"X-Requested-With": "agent-ui"}


def fill(
    root: Path, *, agent: str, prompt_dir: str, prompt: str, skill: str, prompt_suffix: str
) -> Path:
    (root / "agents").mkdir(parents=True)
    (root / "agents" / f"{agent}.md").write_text(f"---\ndescription: {agent} agent\n---\n")
    (root / prompt_dir).mkdir(parents=True)
    (root / prompt_dir / f"{prompt}{prompt_suffix}").write_text(
        "---\ndescription: p\n---\nDo it.\n"
    )
    (root / "skills" / skill).mkdir(parents=True)
    (root / "skills" / skill / "SKILL.md").write_text(f"---\nname: {skill}\ndescription: s\n---\n")
    return root


@pytest.fixture
def setup(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    claude_default, copilot_default = tmp_path / "claude", tmp_path / "copilot"
    claude_default.mkdir()
    copilot_default.mkdir()
    custom_claude = fill(
        tmp_path / "my-claude",
        agent="reviewer",
        prompt_dir="commands",
        prompt="ship",
        skill="pdf",
        prompt_suffix=".md",
    )
    app = create_app(
        {
            "claude": ClaudeProvider(claude_default),
            "copilot": CopilotProvider(copilot_default),
            "fake": FakeProvider(),
        },
        frontend_dist=tmp_path / "none",
        data_dir=tmp_path / "data",
        run_indexer=False,
        ask_rules_path=tmp_path / "ask.json",
    )
    return TestClient(app, base_url="http://127.0.0.1"), custom_claude, tmp_path


def test_providers_support_the_override() -> None:
    assert isinstance(ClaudeProvider(Path("/x")), CatalogHomeAware)
    assert not isinstance(FakeProvider(), CatalogHomeAware)


def test_default_is_the_provider_home_and_fake_providers_are_skipped(setup) -> None:  # type: ignore[no-untyped-def]
    client, _, _ = setup
    body = client.get("/api/control/settings").json()["catalog_homes"]
    assert set(body) == {"claude", "copilot"}
    assert body["claude"]["path"] == "" and body["claude"]["default"].endswith("claude")
    assert body["claude"]["found"] == {"agents": 0, "prompts": 0, "skills": 0}


def test_saving_a_folder_changes_what_the_catalog_lists_and_reports_counts(setup) -> None:  # type: ignore[no-untyped-def]
    client, custom, tmp_path = setup
    r = client.put(
        "/api/control/settings", headers=H, json={"catalog_homes": {"claude": str(custom)}}
    )
    assert r.status_code == 200
    assert r.json()["catalog_homes"]["claude"]["found"] == {"agents": 1, "prompts": 1, "skills": 1}
    cat = client.get("/api/control/catalog", params={"provider": "claude"}).json()
    assert [a["name"] for a in cat["agents"]] == ["reviewer"]
    assert [s["command"] for s in cat["skills"]] == ["/pdf"]
    assert [p["name"] for p in cat["prompts"]] == ["ship"]
    assert (tmp_path / "data" / "settings.json").is_file()


def test_blank_goes_back_to_the_default(setup) -> None:  # type: ignore[no-untyped-def]
    client, custom, _ = setup
    client.put("/api/control/settings", headers=H, json={"catalog_homes": {"claude": str(custom)}})
    client.put("/api/control/settings", headers=H, json={"catalog_homes": {"claude": "  "}})
    assert client.get("/api/control/catalog", params={"provider": "claude"}).json()["agents"] == []
    assert client.get("/api/control/settings").json()["catalog_homes"]["claude"]["path"] == ""


def test_a_bad_path_is_refused_with_a_reason_and_nothing_is_saved(setup) -> None:  # type: ignore[no-untyped-def]
    client, custom, tmp_path = setup
    r = client.put(
        "/api/control/settings",
        headers=H,
        json={"catalog_homes": {"claude": str(custom), "copilot": "~/definitely/missing"}},
    )
    assert r.status_code == 400 and "does not exist" in r.json()["detail"]
    assert not (tmp_path / "data" / "settings.json").exists()
    assert (
        client.put(
            "/api/control/settings", headers=H, json={"catalog_homes": {"nope": "/"}}
        ).status_code
        == 404
    )


def test_the_setting_needs_the_csrf_header(setup) -> None:  # type: ignore[no-untyped-def]
    client, custom, _ = setup
    assert (
        client.put(
            "/api/control/settings", json={"catalog_homes": {"claude": str(custom)}}
        ).status_code
        == 403
    )


def test_a_saved_setting_applies_at_startup(tmp_path: Path) -> None:
    custom = fill(
        tmp_path / "c",
        agent="a1",
        prompt_dir="commands",
        prompt="p1",
        skill="s1",
        prompt_suffix=".md",
    )
    CatalogHomes(tmp_path / "data" / "settings.json").save({"claude": str(custom)})
    provider = ClaudeProvider(tmp_path / "empty")
    create_app(
        {"claude": provider},
        frontend_dist=tmp_path / "none",
        data_dir=tmp_path / "data",
        run_indexer=False,
        ask_rules_path=tmp_path / "a.json",
    )
    assert provider.catalog_counts() == {"agents": 1, "prompts": 1, "skills": 1}


def test_a_broken_settings_file_means_defaults_not_a_crash(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{ nope")
    assert CatalogHomes(path).load() == {}


async def test_copilot_reads_skills_from_its_folder(tmp_path: Path) -> None:
    home = fill(
        tmp_path / "cp",
        agent="mine",
        prompt_dir="prompts",
        prompt="fix",
        skill="release-notes",
        prompt_suffix=".prompt.md",
    )
    counts = CopilotProvider(home).catalog_counts()
    assert counts["skills"] == 1 and counts["prompts"] == 1 and counts["agents"] >= 1
