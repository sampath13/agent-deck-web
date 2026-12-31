"""New-session folders: pasted paths, ~, Finder picker (injected), recents, and the API."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.control import ControlManager
from app.errors import ControlError
from app.folders import check_folder, recent_folders, tidy
from app.main import create_app
from app.models import NewSession
from app.native_picker import parse_output
from app.perms import AskPolicy
from tests.fakes import FakeProvider

H = {"X-Requested-With": "agent-ui"}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "proj").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


# --- tidy and check -----------------------------------------------------------------------------
def test_tidy_strips_quotes_spaces_and_escapes() -> None:
    assert tidy('  "/a/b c"  ') == "/a/b c"
    assert tidy("'/a/b'") == "/a/b"
    assert tidy("/work/My\\ Project") == "/work/My Project"  # dragged into a terminal


def test_tilde_is_expanded(home: Path) -> None:
    result = check_folder("~/proj")
    assert result.ok and result.path == str(home / "proj")
    assert check_folder("~").path == str(home)


def test_reasons_say_what_is_wrong(home: Path) -> None:
    assert "Enter a folder" in check_folder("   ").reason
    assert "full path" in check_folder("relative/dir").reason
    assert (
        "does not exist" in check_folder("~/nope").reason
        and str(home) in check_folder("~/nope").reason
    )
    (home / "file.txt").write_text("x")
    assert "file, not a folder" in check_folder("~/file.txt").reason


def test_trailing_slashes_and_dots_are_normalised(home: Path) -> None:
    assert check_folder(f"{home}/proj/").path == str(home / "proj")
    assert check_folder(f"{home}/proj/../proj").path == str(home / "proj")


def test_osascript_output() -> None:
    assert parse_output(0, "/work/proj/\n") == "/work/proj"
    assert parse_output(0, "/\n") == "/"
    assert parse_output(1, "") is None  # the user pressed Cancel
    assert parse_output(0, "  \n") is None


# --- recents ------------------------------------------------------------------------------------
def test_recents_are_distinct_existing_newest_first_and_skip_job_folders(tmp_path: Path) -> None:
    a, b, jobs = tmp_path / "a", tmp_path / "b", tmp_path / "data" / "jobs"
    for d in (a, b, jobs, jobs / "x"):
        d.mkdir(parents=True)
    rows = [
        {"cwd": str(a), "updated_at": "2025-01-01T00:00:00Z"},
        {"cwd": str(b), "updated_at": "2025-03-01T00:00:00Z"},
        {"cwd": str(a), "updated_at": "2025-02-01T00:00:00Z"},  # duplicate folder
        {"cwd": str(jobs / "x"), "updated_at": "2025-04-01T00:00:00Z"},  # a job session
        {"cwd": str(tmp_path / "gone"), "updated_at": "2025-05-01T00:00:00Z"},  # deleted since
        {"cwd": "", "updated_at": "2025-06-01T00:00:00Z"},
    ]
    assert recent_folders(rows, jobs) == [str(b), str(a)]


# --- creating a session ------------------------------------------------------------------------
async def test_create_accepts_a_tilde_path_and_explains_failures(home: Path) -> None:
    provider = FakeProvider()
    manager = ControlManager({"fake": provider}, AskPolicy.defaults())
    sid = await manager.create("fake", NewSession(cwd="~/proj"))
    assert manager.list()[0]["cwd"] == str(home / "proj")
    await manager.held[("fake", sid)].task  # type: ignore[misc]
    with pytest.raises(ControlError) as err:
        await manager.create("fake", NewSession(cwd="~/missing"))
    assert (
        err.value.status == 400
        and "does not exist" in err.value.detail
        and "~" not in err.value.detail
    )


# --- the API ------------------------------------------------------------------------------------
@pytest.fixture
def client(home: Path, tmp_path: Path) -> TestClient:
    picked: list[str | None] = [str(home / "proj")]

    async def picker() -> str | None:
        return picked.pop(0) if picked else None

    app = create_app(
        {"fake": FakeProvider()},
        frontend_dist=tmp_path / "none",
        data_dir=tmp_path / "data",
        run_indexer=False,
        ask_rules_path=tmp_path / "ask.json",
        folder_picker=picker,
    )
    return TestClient(app, base_url="http://127.0.0.1")


def test_check_route(client: TestClient, home: Path) -> None:
    ok = client.get("/api/control/folder/check", params={"path": "~/proj"}).json()
    assert ok == {"ok": True, "path": str(home / "proj"), "reason": ""}
    bad = client.get("/api/control/folder/check", params={"path": "~/nope"}).json()
    assert bad["ok"] is False and "does not exist" in bad["reason"]


def test_pick_route_returns_the_choice_then_null_on_cancel(client: TestClient, home: Path) -> None:
    assert client.post("/api/control/folder/pick", headers=H).json() == {"path": str(home / "proj")}
    assert client.post("/api/control/folder/pick", headers=H).json() == {"path": None}  # cancelled


def test_pick_route_needs_the_csrf_header(client: TestClient) -> None:
    assert client.post("/api/control/folder/pick").status_code == 403


def test_recents_route(client: TestClient) -> None:
    assert client.get("/api/control/folders").json() == {"folders": []}  # nothing indexed yet


def test_create_route_returns_the_reason_in_detail(client: TestClient) -> None:
    r = client.post(
        "/api/control/sessions", headers=H, json={"provider": "fake", "cwd": "relative/dir"}
    )
    assert r.status_code == 400 and "full path" in r.json()["detail"]


# --- the native dialog, per platform (no screen needed: commands and parsing are pure) ------------
def test_each_platform_gets_its_own_dialog_command() -> None:
    from app.native_picker import pick_command

    mac = pick_command("darwin")
    assert mac is not None and mac[0] == "osascript"
    win = pick_command("win32")
    assert (
        win is not None
        and win[0] == "powershell"
        and "-STA" in win
        and "FolderBrowserDialog" in win[-1]
    )


def test_linux_prefers_zenity_then_kdialog_then_tk() -> None:
    from app.native_picker import pick_command

    def only(*names: str):  # type: ignore[no-untyped-def]
        return lambda n: f"/usr/bin/{n}" if n in names else None

    assert pick_command("linux", only("zenity", "kdialog"))[0] == "zenity"  # type: ignore[index]
    assert pick_command("linux", only("kdialog"))[0] == "kdialog"  # type: ignore[index]
    tk = pick_command("linux", only(), python="/py")
    assert tk is not None and tk[:2] == ["/py", "-c"] and "tkinter" in tk[2]


def test_dialog_output_for_windows_paths_and_cancel() -> None:
    assert parse_output(0, "C:\\Users\\someone\\proj\\\r\n") == "C:\\Users\\someone\\proj"
    assert parse_output(0, "C:\\") == "C:\\"  # a drive root keeps its separator
    assert parse_output(0, "/work/proj/") == "/work/proj"
    assert parse_output(0, "/") == "/"
    assert parse_output(1, "C:\\x") is None  # cancelled
    assert parse_output(0, "") is None


async def test_a_missing_dialog_tool_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.native_picker as native

    monkeypatch.setattr(
        native, "pick_command", lambda platform: ["definitely-not-a-real-binary-xyz"]
    )
    with pytest.raises(OSError, match="Paste the path instead"):
        await native.pick_folder()
    monkeypatch.setattr(native, "pick_command", lambda platform: None)
    with pytest.raises(OSError, match="No folder dialog"):
        await native.pick_folder()
