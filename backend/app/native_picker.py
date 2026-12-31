"""Open the operating system's own "choose a folder" dialog on the machine running the server.

A browser cannot reveal the real path of a folder the person picks, so the local server opens a
native dialog instead. That is acceptable because the server only listens on 127.0.0.1 and the
route needs the CSRF header. One command per platform, chosen by ``pick_command`` (pure, so it can
be tested without a screen); anything unavailable says so and the person pastes the path instead.
"""

from __future__ import annotations

import asyncio
import shutil
import sys
from collections.abc import Callable

PICK_TIMEOUT_S = 300
PROMPT = "Choose the folder for the new session"

_MAC = f'POSIX path of (choose folder with prompt "{PROMPT}")'
# -STA: the Windows folder dialog needs a single-threaded apartment.
_WINDOWS = (
    "Add-Type -AssemblyName System.Windows.Forms; "
    "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
    f"$f.Description = '{PROMPT}'; $f.ShowNewFolderButton = $true; "
    "if ($f.ShowDialog() -eq 'OK') { [Console]::Out.Write($f.SelectedPath) } else { exit 1 }"
)
# Tk ships with most Python installs and works on any desktop, so it is the Linux fallback.
_TK = (
    "import sys, tkinter as tk\n"
    "from tkinter import filedialog\n"
    "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
    f"p = filedialog.askdirectory(title='{PROMPT}')\n"
    "sys.stdout.write(p or ''); sys.exit(0 if p else 1)\n"
)


def pick_command(
    platform: str, which: Callable[[str], str | None] = shutil.which, python: str = sys.executable
) -> list[str] | None:
    """The command that opens a folder dialog and prints the chosen path, or None if none exists."""
    if platform == "darwin":
        return ["osascript", "-e", _MAC]
    if platform == "win32":
        return ["powershell", "-NoProfile", "-STA", "-Command", _WINDOWS]
    if which("zenity"):
        return ["zenity", "--file-selection", "--directory", f"--title={PROMPT}"]
    if which("kdialog"):
        return ["kdialog", "--getexistingdirectory", "."]
    return [python, "-c", _TK]  # fails cleanly (non-zero exit) when tkinter is missing


def parse_output(returncode: int, stdout: str) -> str | None:
    """The chosen folder, or None if the person cancelled (every dialog exits non-zero then)."""
    if returncode != 0:
        return None
    chosen = stdout.strip()
    if not chosen:
        return None
    trimmed = chosen.rstrip("/\\")
    if not trimmed or trimmed.endswith(":"):  # "/" and "C:\" are roots: keep the separator
        return chosen[: len(trimmed) + 1]
    return trimmed


async def pick_folder() -> str | None:
    """Open the dialog and wait. Raises OSError with a plain message if none can be opened."""
    command = pick_command(sys.platform)
    if command is None:
        raise OSError("No folder dialog is available on this system. Paste the path instead.")
    try:
        proc = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    except OSError as exc:
        raise OSError(
            f"Could not open a folder dialog ({command[0]} is missing). Paste the path instead."
        ) from exc
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), PICK_TIMEOUT_S)
    except TimeoutError:
        proc.kill()
        return None
    return parse_output(proc.returncode or 0, out.decode("utf-8", errors="replace"))
