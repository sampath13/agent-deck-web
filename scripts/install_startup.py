"""Install or remove the login-time LaunchAgent for the server (macOS).

  python scripts/install_startup.py --print       show the plist, change nothing
  python scripts/install_startup.py               install and start now
  python scripts/install_startup.py --uninstall   stop and remove
"""

from __future__ import annotations

import argparse
import plistlib
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))

from app import launchagent  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--print", action="store_true", dest="show")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--port", default=launchagent.DEFAULT_PORT)
    args = parser.parse_args()
    python = REPO / "backend" / ".venv" / "bin" / "python"
    if args.show:
        sys.stdout.buffer.write(plistlib.dumps(launchagent.render_plist(REPO, python, port=args.port)))
        return 0
    if args.uninstall:
        print("removed" if launchagent.uninstall() else "was not installed")
        return 0
    if not python.exists():
        print("Run scripts/setup.sh first (the virtual environment is missing).", file=sys.stderr)
        return 1
    print(f"installed: {launchagent.install(REPO, python, args.port)}")
    print(f"serving at http://127.0.0.1:{args.port}  (log: {REPO / 'logs' / 'server.log'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
