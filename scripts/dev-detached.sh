#!/usr/bin/env bash
# Run the dev servers (API with reload on 8765, Vite on 5173) DETACHED from the terminal, so they
# keep running after you close it or exit Claude Code. They stop at logout or reboot.
# For a server that survives reboots, use scripts/install_startup.py instead.
#
#   scripts/dev-detached.sh start | stop | status
set -euo pipefail
cd "$(dirname "$0")/.."
LOGS=logs; mkdir -p "$LOGS"
API_PORT=8765; WEB_PORT=5173

# Start a command in its own session (so closing the terminal cannot signal it); record its pid.
launch() { # name command...
  local name="$1"; shift
  nohup python3 -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' "$@" \
    >"$LOGS/dev-$name.log" 2>&1 < /dev/null &
  echo $! > "$LOGS/dev-$name.pid"
}

running() { [ -f "$LOGS/dev-$1.pid" ] && kill -0 "$(cat "$LOGS/dev-$1.pid")" 2>/dev/null; }

port_busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

case "${1:-status}" in
  start)
    for p in $API_PORT $WEB_PORT; do
      if port_busy $p && ! running api && ! running web; then
        echo "Port $p is already in use by something this script did not start. Not starting." >&2; exit 1
      fi
    done
    running api || launch api backend/.venv/bin/python -m uvicorn app.main:app_factory --factory \
      --app-dir backend --host 127.0.0.1 --port $API_PORT --reload \
      --reload-dir backend/app
    running web || launch web npm --prefix frontend run dev
    for _ in $(seq 1 40); do
      curl -sf "http://127.0.0.1:$API_PORT/api/health" >/dev/null 2>&1 && curl -sf "http://127.0.0.1:$WEB_PORT/" >/dev/null 2>&1 && break
      sleep 0.4
    done
    "$0" status ;;
  stop)
    for name in api web; do
      if running $name; then kill -- -"$(cat "$LOGS/dev-$name.pid")" 2>/dev/null || kill "$(cat "$LOGS/dev-$name.pid")" 2>/dev/null || true; echo "stopped $name"; fi
      rm -f "$LOGS/dev-$name.pid"
    done ;;
  status)
    for pair in "api:$API_PORT:/api/health" "web:$WEB_PORT:/"; do
      IFS=: read -r name port path <<<"$pair"
      code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port$path" || true)
      if running $name; then echo "$name: running (pid $(cat "$LOGS/dev-$name.pid")), http://127.0.0.1:$port -> $code"
      else echo "$name: not running (port $port -> ${code:-none})"; fi
    done ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
