#!/usr/bin/env bash
# Runs the checks GitHub runs (.github/workflows/checks.yml), one line each. A check's output only shows when it fails.
#
#   scripts/check.sh                  everything
#   scripts/check.sh lint backend     just these
#
# Checks: secrets, lint, backend, typecheck, build, pixels, browser.
# scripts/setup.sh installs what they need (FRAMETXT_PYTHON: another Python than backend/.venv; without FastAPI in it
# most backend tests are skipped, not failed). The last two start Chromium, which a sandbox may refuse.
set -u
cd "$(dirname "$0")/.." || exit 2
root=$PWD

all="secrets lint backend typecheck build pixels browser"
checks=${*:-$all}
for check in $checks; do
  case " $all " in
    *" $check "*) ;;
    *) echo "Unknown check: $check. Checks: $all" >&2; exit 2 ;;
  esac
done

python=${FRAMETXT_PYTHON:-}
[ -n "$python" ] || python=$root/backend/.venv/bin/python
[ -x "$python" ] || python=$(command -v "$python" || command -v python3)
ruff=$root/backend/.venv/bin/ruff
[ -x "$ruff" ] || ruff=ruff
shellcheck=$root/backend/.venv/bin/shellcheck
[ -x "$shellcheck" ] || shellcheck=shellcheck

secrets() { python3 scripts/scan_secrets.py HEAD && python3 scripts/scan_secrets.py; }  # pushed or not, then uncommitted
lint() {  # from the root, so ruff.toml counts
  set -o pipefail  # or no list of scripts would pass
  "$ruff" check backend/app backend/tests scripts testenv &&
    git ls-files -z --cached --others --exclude-standard '*.sh' .githooks | xargs -0 "$shellcheck" -x --severity=warning
}
backend() { cd backend && FRAMETXT_UPDATE_CHECK=0 "$python" -m pytest -q -n auto; }
typecheck() { cd frontend && npm run typecheck; }
build() { cd frontend && npm run build; }
pixels() { cd frontend && FRAMETXT_PYTHON=$python npm run test:pixels; }
browser() { cd frontend && FRAMETXT_PYTHON=$python npm run test:browser; }

logs=$(mktemp -d)
failed=0

case " $checks " in
  *" typecheck "* | *" build "* | *" pixels "* | *" browser "*)
    # Installed for this package-lock.json already? npm keeps its own copy of it in node_modules.
    if [ ! frontend/node_modules/.package-lock.json -nt frontend/package-lock.json ]; then
      if ! (cd frontend && npm ci --no-audit --no-fund) >"$logs/npm.log" 2>&1; then
        echo "FAILED  npm ci"
        tail -40 "$logs/npm.log"
        exit 1
      fi
    fi
    ;;
esac

for check in $checks; do
  start=$SECONDS
  if ("$check") >"$logs/$check.log" 2>&1; then
    printf 'ok      %-10s %3d s\n' "$check" $((SECONDS - start))
  else
    failed=1
    printf 'FAILED  %-10s %3d s   whole output: %s\n' "$check" $((SECONDS - start)) "$logs/$check.log"
    tail -40 "$logs/$check.log"
  fi
done

[ "$failed" = 1 ] || rm -rf "$logs"
exit "$failed"
