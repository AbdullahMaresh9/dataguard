#!/bin/bash
# Builds the ready-to-run folder on Linux/macOS — the same spec as the Windows build
# (scripts/windows/build_package.ps1). Used to validate the packaging (spec, frozen paths, smoke)
# without a Windows machine; the shipped artifact is the Windows build.
#
#   scripts/build_package.sh [out dir]        (default: release/)
#
# Environment: BUILD_VENV (default ~/.cache/dg-build-venv), PYTHON (default python3.13),
#              SKIP_FRONTEND=1 to reuse apps/web/dist.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$REPO/release}"
VENV="${BUILD_VENV:-$HOME/.cache/dg-build-venv}"
PY="${PYTHON:-python3.13}"
VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$REPO/backend/app/core/config.py")"
PLATFORM="$(uname -s | tr '[:upper:]' '[:lower:]')-$(uname -m)"
NAME="DataGuardExcel-$VERSION-$PLATFORM"
start=$(date +%s)

if [ "${SKIP_FRONTEND:-0}" != "1" ]; then
  (cd "$REPO" && npm ci --no-audit --no-fund && npm run build)
fi
python3 "$REPO/scripts/check_offline_dist.py" "$REPO/apps/web/dist"

if [ ! -x "$VENV/bin/pyinstaller" ]; then
  if command -v uv >/dev/null; then UV=(uv); else UV=("$PY" -m uv); fi
  "${UV[@]}" venv --python "$PY" "$VENV"
  "${UV[@]}" pip install --python "$VENV/bin/python" --require-hashes -r "$REPO/backend/requirements-build.lock"
fi

rm -rf "$OUT/build" "$OUT/DataGuardExcel" "$OUT/$NAME.tar.gz"
mkdir -p "$OUT"
(cd "$REPO" && "$VENV/bin/pyinstaller" --noconfirm --clean --log-level WARN \
  --distpath "$OUT/build/dist" --workpath "$OUT/build/work" packaging/DataGuardExcel.spec)
mv "$OUT/build/dist/DataGuardExcel" "$OUT/DataGuardExcel"
cp "$REPO/packaging/README.txt" "$OUT/DataGuardExcel/README.txt"
cat "$REPO/packaging/NOTICES_HEADER.md" "$REPO/docs/reports/licenses_runtime.md" \
  >"$OUT/DataGuardExcel/THIRD_PARTY_LICENSES.md"
tar -C "$OUT" -czf "$OUT/$NAME.tar.gz" DataGuardExcel
(cd "$OUT" && sha256sum "$NAME.tar.gz" >"$NAME.tar.gz.sha256")

bytes=$(du -sb "$OUT/DataGuardExcel" | cut -f1)
files=$(find "$OUT/DataGuardExcel" -type f | wc -l)
archive=$(stat -c %s "$OUT/$NAME.tar.gz")
cat >"$OUT/build-info.json" <<JSON
{
  "version": "$VERSION",
  "platform": "$PLATFORM",
  "commit": "$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo unknown)",
  "python": "$("$VENV/bin/python" -c 'import platform; print(platform.python_version())')",
  "pyinstaller": "$("$VENV/bin/pyinstaller" --version)",
  "folderBytes": $bytes,
  "folderMb": $(python3 -c "print(round($bytes / 2**20, 1))"),
  "files": $files,
  "archive": "$NAME.tar.gz",
  "archiveMb": $(python3 -c "print(round($archive / 2**20, 1))"),
  "buildSeconds": $(($(date +%s) - start))
}
JSON
cat "$OUT/build-info.json"
