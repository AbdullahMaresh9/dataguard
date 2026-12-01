#!/usr/bin/env bash
# Development helper (Linux/macOS): runs the backend on 127.0.0.1:8765 and the Vite dev server on
# 127.0.0.1:5173 (proxying /api and /auth to the backend). Open the printed one-time link
# (http://127.0.0.1:5173/auth/bootstrap?otp=...) to sign in. Ctrl+C stops both.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
( cd "$ROOT/backend" && DG_DEV_ORIGIN="${DG_DEV_ORIGIN:-http://127.0.0.1:5173}" exec .venv/bin/python -m app --port 8765 --no-browser ) &
BACK=$!
trap 'kill $BACK 2>/dev/null || true' EXIT INT TERM
cd "$ROOT" && npm run dev
