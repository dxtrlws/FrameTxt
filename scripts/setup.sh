#!/usr/bin/env bash
# Gets a checkout ready for scripts/check.sh and turns on the push hook. Safe to run again: it only adds what's missing.
# Run it once in a new clone or worktree.
# It downloads packages and writes to .git/hooks, which a sandbox may refuse.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x backend/.venv/bin/python ]; then
  found=
  for python in python3.12 python3.13 python3.14 python3; do
    if "$python" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then found=$python; break; fi
  done
  [ -n "$found" ] || { echo "FrameTxt needs Python 3.12 or newer." >&2; exit 1; }
  "$found" -m venv backend/.venv
fi
backend/.venv/bin/python -m pip install -q --disable-pip-version-check -r backend/requirements-dev.txt ruff shellcheck-py
backend/.venv/bin/python -c 'import fastapi.testclient, joserfc' || {
  echo "The Python packages are only half installed. Delete backend/.venv and run this again, outside any sandbox." >&2
  exit 1
}

(
  cd frontend
  # npm keeps its own copy of package-lock.json in node_modules
  [ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --no-audit --no-fund
  npx playwright install chromium
)

# The push hook, shared by every worktree. Hooks someone set up themselves are left alone.
hook=$(git rev-parse --git-common-dir)/hooks/pre-push
if [ -n "$(git config core.hooksPath || true)" ] || { [ -e "$hook" ] && ! grep -q scan_secrets "$hook"; }; then
  echo "You have git hooks of your own, so the push hook isn't on. Call .githooks/pre-push from yours." >&2
  exit 1
fi
mkdir -p "$(dirname "$hook")"
cp .githooks/pre-push "$hook"

echo "Ready: scripts/check.sh runs every check."
