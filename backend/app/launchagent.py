"""Build, install and remove the macOS LaunchAgent that starts the server at login.

The plist is generated (never hand-edited) from the paths of THIS checkout, so nothing personal
is committed. Installing is an explicit action: ``python scripts/install_startup.py``.
"""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = "com.agent-sessions-ui"
DEFAULT_PORT = "8770"


def agent_path(label: str = LABEL, home: Path | None = None) -> Path:
    return (home or Path.home()) / "Library" / "LaunchAgents" / f"{label}.plist"


def render_plist(
    repo: Path,
    python: Path,
    *,
    label: str = LABEL,
    port: str = DEFAULT_PORT,
    home: Path | None = None,
) -> dict[str, object]:
    """The LaunchAgent definition: run at login, restart if it exits, log to ``logs/server.log``."""
    logs = repo / "logs"
    user_home = home or Path.home()
    return {
        "Label": label,
        "ProgramArguments": [str(python), str(repo / "scripts" / "serve.py")],
        "WorkingDirectory": str(repo),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 30,  # a crash loop restarts at most every 30 s
        "StandardOutPath": str(logs / "server.log"),
        "StandardErrorPath": str(logs / "server.log"),
        "EnvironmentVariables": {
            "AGENT_UI_PORT": port,
            "PYTHONUNBUFFERED": "1",
            # launchd starts with a minimal PATH; the claude and copilot CLIs must be findable.
            "PATH": ":".join(
                [
                    str(user_home / ".local" / "bin"),
                    "/opt/homebrew/bin",
                    "/usr/local/bin",
                    "/usr/bin",
                    "/bin",
                ]
            ),
        },
    }


def write_plist(repo: Path, python: Path, target: Path, **kwargs: object) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    (repo / "logs").mkdir(parents=True, exist_ok=True)
    with target.open("wb") as fh:
        plistlib.dump(render_plist(repo, python, **kwargs), fh)  # type: ignore[arg-type]
    return target


def _launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, check=False)


def install(repo: Path, python: Path, port: str = DEFAULT_PORT) -> str:
    if sys.platform != "darwin":
        raise RuntimeError("the LaunchAgent is for macOS only")
    target = write_plist(repo, python, agent_path(), port=port)
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{LABEL}")  # replace a previous install quietly
    result = _launchctl("bootstrap", domain, str(target))
    if result.returncode != 0:
        raise RuntimeError(f"launchctl bootstrap failed: {result.stderr.strip()}")
    return str(target)


def uninstall() -> bool:
    target = agent_path()
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    if target.exists():
        target.unlink()
        return True
    return False
