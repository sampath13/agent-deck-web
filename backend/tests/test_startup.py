"""Milestone 6: log rotation and the LaunchAgent definition (generated, never installed here)."""

from __future__ import annotations

import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app import launchagent
from app.logs import rotate_log

REPO = Path("/opt/example/agent-ui")  # a made-up path: nothing real is committed
PY = REPO / "backend" / ".venv" / "bin" / "python"


def test_rotate_log_copies_then_truncates_in_place(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    log.write_bytes(b"x" * 100)
    inode = log.stat().st_ino
    assert rotate_log(log, max_bytes=50) is True
    assert (tmp_path / "server.log.old").read_bytes() == b"x" * 100
    assert log.stat().st_size == 0
    assert log.stat().st_ino == inode  # the same file: launchd's open handle keeps working


def test_rotate_log_leaves_small_or_missing_files_alone(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    assert rotate_log(log) is False
    log.write_text("small")
    assert rotate_log(log, max_bytes=50) is False and log.read_text() == "small"
    assert not (tmp_path / "server.log.old").exists()


def test_rotate_log_overwrites_the_previous_old_file(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    (tmp_path / "server.log.old").write_text("ancient")
    log.write_text("y" * 10)
    rotate_log(log, max_bytes=5)
    assert (tmp_path / "server.log.old").read_text() == "y" * 10


def test_rotate_log_never_raises(tmp_path: Path) -> None:
    assert rotate_log(tmp_path) is False  # a directory, not a file


def test_plist_content() -> None:
    plist = launchagent.render_plist(REPO, PY, port="9999", home=Path("/home/someone"))
    assert plist["Label"] == "com.agent-sessions-ui"
    assert plist["ProgramArguments"] == [str(PY), str(REPO / "scripts" / "serve.py")]
    assert plist["RunAtLoad"] is True and plist["KeepAlive"] is True
    assert (
        plist["StandardOutPath"] == plist["StandardErrorPath"] == str(REPO / "logs" / "server.log")
    )
    env = plist["EnvironmentVariables"]
    assert isinstance(env, dict) and env["AGENT_UI_PORT"] == "9999"
    assert "/opt/homebrew/bin" in env["PATH"] and "/home/someone/.local/bin" in env["PATH"]


def test_plist_is_valid_and_binds_nothing_but_loopback_by_design(tmp_path: Path) -> None:
    target = launchagent.write_plist(tmp_path / "repo", PY, tmp_path / "LaunchAgents" / "x.plist")
    data = plistlib.loads(target.read_bytes())
    assert data["Label"] == launchagent.LABEL
    assert (tmp_path / "repo" / "logs").is_dir()  # the log folder exists before launchd opens it
    # The server itself only ever binds 127.0.0.1 (see scripts/serve.py); the plist sets no host.
    assert "0.0.0.0" not in target.read_text()


@pytest.mark.skipif(sys.platform != "darwin" or shutil.which("plutil") is None, reason="macOS only")
def test_plist_passes_plutil_lint(tmp_path: Path) -> None:
    target = launchagent.write_plist(tmp_path / "repo", PY, tmp_path / "a.plist")
    result = subprocess.run(["plutil", "-lint", str(target)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_agent_path_is_under_launchagents() -> None:
    assert launchagent.agent_path(home=Path("/h")) == Path(
        "/h/Library/LaunchAgents/com.agent-sessions-ui.plist"
    )


def test_serve_script_binds_loopback_only() -> None:
    source = (Path(__file__).resolve().parents[2] / "scripts" / "serve.py").read_text()
    assert 'HOST = "127.0.0.1"' in source and "0.0.0.0" not in source.replace("# never 0.0.0.0", "")


def test_install_script_print_mode_changes_nothing() -> None:
    script = Path(__file__).resolve().parents[2] / "scripts" / "install_startup.py"
    result = subprocess.run([sys.executable, str(script), "--print"], capture_output=True)
    assert result.returncode == 0
    assert plistlib.loads(result.stdout)["Label"] == launchagent.LABEL


def test_serve_script_logs_to_a_file_flushed_per_line(tmp_path: Path) -> None:
    import importlib.util
    import logging

    spec = importlib.util.spec_from_file_location(
        "serve_script", Path(__file__).resolve().parents[2] / "scripts" / "serve.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = logging.getLogger()
    saved = root.handlers[:]
    try:
        root.handlers.clear()
        module.setup_logging(tmp_path / "logs" / "server.log")
        logging.getLogger("app.control").warning("releasing x: opened elsewhere")
        for handler in root.handlers:
            handler.flush()
        assert "releasing x: opened elsewhere" in (tmp_path / "logs" / "server.log").read_text()
    finally:
        for handler in root.handlers:
            handler.close()
        root.handlers[:] = saved
