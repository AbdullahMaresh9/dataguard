#!/bin/bash
# E2E runner: starts a fresh backend that serves the built frontend, then runs one script.
#
#   scripts/e2e/run.sh [phase4|phase4_scale|phase5|phase6]
#
# Environment:
#   PW_DIR    directory with `playwright` + `axe-core` installed (default /tmp/pw)
#   FIXTURES  directory with the fixtures from scripts/gen_fixtures.py (+ students_500k.xlsx for the
#             scale run; see docs/reports/PHASE4_REPORT.md) (default ~/.cache/e2e-fx)
#   DATA_DIR  throw-away data dir (default ~/.cache/e2e-data — deleted on every run)
#   SHOTS_DIR screenshot dir (default docs/reports/<script>-e2e)
#   DG_BIN    run this packaged launcher (scripts/build_package.sh output) instead of the backend
#             venv; the frontend then comes from the bundle (Phase 9 package E2E)
# Prerequisite: `npm run build` (apps/web/dist) and the backend venv.
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
PW_DIR="${PW_DIR:-/tmp/pw}"
FIXTURES="${FIXTURES:-$HOME/.cache/e2e-fx}"
DATA_DIR="${DATA_DIR:-$HOME/.cache/e2e-data}"
SCRIPT="${1:-phase4}"
SHOTS="${SHOTS_DIR:-$REPO/docs/reports/${SCRIPT%_scale}-e2e}"
LOG="$(mktemp)"

if [ -f "$DATA_DIR.pid" ]; then kill "$(cat "$DATA_DIR.pid")" 2>/dev/null; sleep 3; fi
rm -rf "$DATA_DIR"
cd "$REPO/backend" || exit 2
if [ -n "${DG_BIN:-}" ]; then
  DG_DATA_DIR="$DATA_DIR" DG_PORT=8765 nohup "$DG_BIN" --no-browser >"$LOG" 2>&1 &
else
  DG_DATA_DIR="$DATA_DIR" DG_WEB_DIST_DIR="$REPO/apps/web/dist" DG_PORT=8765 \
    nohup .venv/bin/python -m app --no-browser >"$LOG" 2>&1 &
fi
echo $! >"$DATA_DIR.pid"
for _ in $(seq 1 40); do grep -q "otp=" "$LOG" && break; sleep 1; done
URL=$(grep -o "http://127.0.0.1:8765/auth/bootstrap?otp=[^ ]*" "$LOG" | head -1)
[ -n "$URL" ] || { cat "$LOG"; exit 2; }

mkdir -p "$SHOTS"
cd "$PW_DIR" || exit 2
PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$PW_DIR/browsers}" \
  timeout 900 node "$REPO/scripts/e2e/$SCRIPT.mjs" "$URL" "$FIXTURES" "$SHOTS"
status=$?
kill "$(cat "$DATA_DIR.pid")" 2>/dev/null
rm -f "$DATA_DIR.pid"
exit $status
