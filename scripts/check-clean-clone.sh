#!/usr/bin/env bash
# Prove the committed repository works from nothing: clone it, run setup, test it, start it.
# Uses empty Copilot/Claude folders, so it never reads your real sessions. Needs network.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
PORT="${CHECK_PORT:-8795}"
SERVER_PID=""
cleanup() { [ -n "$SERVER_PID" ] && kill "$SERVER_PID" 2>/dev/null || true; rm -rf "$WORK"; }
trap cleanup EXIT

if [ -n "$(git -C "$REPO" status --porcelain)" ]; then
  echo "NOTE: uncommitted changes are NOT part of a clone; commit first to test them." >&2
fi
git clone --quiet "$REPO" "$WORK/clone"
cd "$WORK/clone"

echo "== setup"; scripts/setup.sh | tail -3
echo "== backend tests"; backend/.venv/bin/python -m pytest -q 2>&1 | tail -2
echo "== frontend unit tests"; npm --prefix frontend test --silent 2>&1 | grep -E "Tests " 

mkdir "$WORK/copilot" "$WORK/claude"
COPILOT_HOME="$WORK/copilot" CLAUDE_CONFIG_DIR="$WORK/claude" AGENT_UI_PORT="$PORT" \
  backend/.venv/bin/python scripts/serve.py >"$WORK/server.log" 2>&1 &
SERVER_PID=$!
for _ in $(seq 1 50); do curl -sf "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 && break; sleep 0.3; done

echo "== running server"
check() { # description expected_status curl-args...
  local desc="$1" want="$2"; shift 2
  local got; got="$(curl -s -o /dev/null -w '%{http_code}' "$@")"
  [ "$got" = "$want" ] && echo "  ok   $desc ($got)" || { echo "  FAIL $desc: wanted $want, got $got"; exit 1; }
}
check "health" 200 "http://127.0.0.1:$PORT/api/health"
check "single-page app is served" 200 "http://127.0.0.1:$PORT/"
check "list works with empty provider folders" 200 "http://127.0.0.1:$PORT/api/sessions"
check "foreign Host rejected on the API" 400 -H 'Host: evil.example' "http://127.0.0.1:$PORT/api/health"
check "foreign Host rejected on a static file" 400 -H 'Host: evil.example' "http://127.0.0.1:$PORT/"
check "state-changing route needs the CSRF header" 403 -X POST "http://127.0.0.1:$PORT/api/control/jobs/x/refresh"
LISTEN="$(lsof -nP -iTCP:"$PORT" -sTCP:LISTEN | awk 'NR==2 {print $9}')"
[ "$LISTEN" = "127.0.0.1:$PORT" ] && echo "  ok   listening only on $LISTEN" || { echo "  FAIL listening on $LISTEN"; exit 1; }
echo "CLEAN CLONE OK"
