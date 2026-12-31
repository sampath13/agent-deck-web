"""Log-file housekeeping for the always-on server."""

from __future__ import annotations

import shutil
from pathlib import Path

MAX_LOG_BYTES = 5 * 1024 * 1024


def rotate_log(path: Path, max_bytes: int = MAX_LOG_BYTES) -> bool:
    """If ``path`` is bigger than ``max_bytes``, keep a copy as ``<name>.old`` and empty it.

    Copy-then-truncate (not rename): launchd keeps the log file open for the whole life of the
    service, so a renamed file would keep receiving the new output.
    Returns True if it rotated.
    """
    try:
        if not path.is_file() or path.stat().st_size <= max_bytes:
            return False
        shutil.copyfile(path, path.with_name(path.name + ".old"))
        with path.open("r+b") as fh:
            fh.truncate(0)
    except OSError:
        return False  # logging problems must never stop the server from starting
    return True
