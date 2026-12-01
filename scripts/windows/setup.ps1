# One-time developer setup on Windows (reference machine: Windows + Excel 365).
# Requires: Python 3.13 (python.org installer), Node 24 LTS, uv 0.13.x (`pip install uv==0.13.10`).
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Push-Location (Join-Path $Root 'backend')
try {
  uv venv --python 3.13 .venv
  $env:VIRTUAL_ENV = (Resolve-Path '.venv').Path
  uv pip install --require-hashes -r requirements-dev.lock
  uv pip install --no-deps -e .
  # Phase 1 verification item: FTS5/JSON availability in the Windows CPython build.
  .\.venv\Scripts\python.exe -c "from app.core.runtime_info import probe_sqlite; print(probe_sqlite())"
}
finally { Pop-Location }
Push-Location $Root
try { npm ci } finally { Pop-Location }
