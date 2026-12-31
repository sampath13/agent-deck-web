"""Start the server. Binds to 127.0.0.1 only; the port comes from AGENT_UI_PORT (default 8770)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.logs import rotate_log  # noqa: E402
from app.main import create_app  # noqa: E402

HOST = "127.0.0.1"  # never 0.0.0.0: the app is for this machine only


def setup_logging(log_file: Path) -> None:
    """Write app logs to logs/server.log (and the console), flushed line by line, so a release or
    a crash is on record even when stdout is redirected and would otherwise sit in a buffer."""
    import logging

    log_file.parent.mkdir(parents=True, exist_ok=True)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(line_buffering=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler()],
    )


def main() -> None:
    log_file = Path(__file__).resolve().parents[1] / "logs" / "server.log"
    rotate_log(log_file)
    setup_logging(log_file)
    port = int(os.environ.get("AGENT_UI_PORT", "8770"))
    uvicorn.run(create_app(), host=HOST, port=port, log_level="info")


if __name__ == "__main__":
    main()
