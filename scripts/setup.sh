#!/usr/bin/env bash
# One-step setup from a fresh clone: Python venv + dependencies, then the frontend build.
#   scripts/setup.sh            full setup, including test tools
#   scripts/setup.sh --no-dev   runtime dependencies only
set -euo pipefail
cd "$(dirname "$0")/.."

REQS=backend/requirements-dev.txt
[ "${1:-}" = "--no-dev" ] && REQS=backend/requirements.txt

# Pick the newest Python that is 3.11 or later.
PYTHON=""
for candidate in python3.13 python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
    PYTHON="$candidate"; break
  fi
done
[ -n "$PYTHON" ] || { echo "Python 3.11 or later is required (try: brew install python@3.13)." >&2; exit 1; }
command -v node >/dev/null 2>&1 || { echo "Node.js is required (try: brew install node)." >&2; exit 1; }

echo "== Python venv ($($PYTHON --version))"
"$PYTHON" -m venv backend/.venv
backend/.venv/bin/python -m pip install --quiet --upgrade pip
backend/.venv/bin/python -m pip install --quiet -r "$REQS"

echo "== Frontend"
npm --prefix frontend install --silent
npm --prefix frontend run build --silent

cat <<'MSG'

Setup complete.
  Run:      backend/.venv/bin/python scripts/serve.py   (http://127.0.0.1:8770)
  Startup:  backend/.venv/bin/python scripts/install_startup.py   (start at login, optional)
  Verify:   scripts/verify.sh
MSG
