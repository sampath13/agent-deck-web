#!/usr/bin/env bash
# Milestone gate: build the frontend assets, then lint, format, type-check and test.
# Exits non-zero on the first failure. A milestone is done only when this passes.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=backend/.venv/bin

echo "== frontend: install + typecheck + build"
npm --prefix frontend install --silent
npm --prefix frontend run build --silent
npm --prefix frontend test --silent

echo "== functional UI tests: headless Edge"
npm --prefix frontend run e2e --silent

echo "== backend: ruff"
$PY/ruff check backend
$PY/ruff format --check backend

echo "== backend: mypy"
$PY/mypy

echo "== backend: pytest"
$PY/python -m pytest -q

echo "== personal-data scan (tracked and new files)"
# --untracked: a brand-new file must be scanned too, not only after it is committed.
# The names to look for are read from this machine, never written here: this file is public too.
terms=(-e "/Users/" -e "@gmail.com" -e "$(id -un)")
email="$(git config --global user.email || true)"
if [ -n "$email" ]; then terms+=(-e "$email"); fi
if git grep --untracked -n -I -i -F "${terms[@]}" -- . ':!docs' ':!frontend/package-lock.json' ':!scripts/verify.sh'; then
  echo "FAIL: possible personal data above"; exit 1
fi
echo "ALL GREEN"
