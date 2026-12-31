"""Explain why a session shows as held by a terminal ("cli"). Prints facts only: no session content.

  backend/.venv/bin/python scripts/diagnose_ownership.py <session-id> [--copilot-home DIR] [--claude-home DIR]

Run it right after the problem appears (while the page says "cli"), and paste the output.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.procutil import is_own, pid_alive  # noqa: E402


def chain(pid: int) -> str:
    parts = []
    try:
        proc: psutil.Process | None = psutil.Process(pid)
        while proc is not None and len(parts) < 8:
            parts.append(f"{proc.pid}:{proc.name()}")
            proc = proc.parent()
    except psutil.Error:
        parts.append("(gone)")
    return " <- ".join(parts)


def servers() -> list[str]:
    out = []
    for p in psutil.process_iter(["pid", "cmdline"]):
        cmd = " ".join(p.info["cmdline"] or [])
        if "uvicorn" in cmd or "serve.py" in cmd:
            out.append(f"{p.info['pid']}: {cmd[:90]}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sid")
    ap.add_argument("--copilot-home", default=os.environ.get("COPILOT_HOME", "~/.copilot"))
    ap.add_argument("--claude-home", default=os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"))
    a = ap.parse_args()
    print("server processes (is_own() is relative to the server, so run this where it runs):")
    for line in servers() or ["  none found"]:
        print("  ", line)
    folder = Path(a.copilot_home).expanduser() / "session-state" / a.sid
    print(f"\ncopilot session folder exists: {folder.is_dir()}")
    for f in sorted(folder.glob("inuse.*")) if folder.is_dir() else []:
        stamp = time.strftime("%H:%M:%S", time.localtime(f.stat().st_mtime))
        digits = f.name.split(".")[1] if f.name.count(".") >= 2 else ""
        pid = int(digits) if digits.isdigit() else None
        print(f"  lock {f.name} (written {stamp}, {f.stat().st_size} bytes)")
        if pid is not None:
            print(f"    alive={pid_alive(pid)}  chain: {chain(pid)}")
    for f in sorted((Path(a.claude_home).expanduser() / "sessions").glob("*.json")):
        if a.sid in f.read_text(errors="replace"):
            print(f"  claude status file {f.name}")
    print("\nIf a lock pid's chain does not contain a server process above, that is the cause.")


if __name__ == "__main__":
    main()
