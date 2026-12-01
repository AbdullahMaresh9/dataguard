#!/usr/bin/env bash
# Development helper (Linux/macOS): runs the backend on 127.0.0.1:8765 and the Vite dev server on
# 127.0.0.1:5173 (proxying /api to the backend). Ctrl+C stops both.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
( cd "$ROOT/backend" && exec .venv/bin/python -m app ) &
BACK=$!
trap 'kill $BACK 2>/dev/null || true' EXIT INT TERM
cd "$ROOT" && npm run dev
