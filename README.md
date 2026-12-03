# DataGuard Excel

Offline-first platform for Excel data quality, matching, duplicate detection and reconciliation.
Arabic-first (RTL) UI with English. Original workbooks are never modified; all edits go to audited working copies.

**V1 scope** (`docs/SCOPE_V1.md`): a local **web app that runs without internet** — no desktop app.
It is shipped as a ready folder with `DataGuardExcel.exe`, which starts the local server and opens the browser.
In scope: files and workspaces, inspection, grid view and cell editing, cleaning, validation, matching,
duplicate detection, reconciliation, corrected-file export, and the audit log.
Out of scope: backups/checkpoints, reports/dashboard, and row move/delete/insert. Undo/Redo, the untouched original
and atomic saving are kept.

> **Status: Phase 1 (repository & environment foundation).** No business features exist yet.
> The only screen shows the real result of `GET /api/v1/system/health` and `/system/info`.
> See `docs/IMPLEMENTATION_ROADMAP.md` and `docs/reports/PHASE1_REPORT.md`.

## Layout

| Path | Contents |
|---|---|
| `backend/` | FastAPI (Python 3.13), layered: `api → application → domain`, `infrastructure` behind interfaces |
| `apps/web/` | React 19 + Vite 8 + TypeScript 6 + Tailwind 4 + shadcn/ui (RTL) + i18next (ar default, en) |
| `shared/contracts/openapi.json` | API contract exported from the backend; the TS client is generated from it |
| `scripts/` | dev runners, OpenAPI export, offline dist check, license gate (`windows/` for PowerShell) |
| `docs/` | SRS, architecture, database, API contracts, Excel preservation, testing, roadmap, ADRs |
| `data/` | runtime data (git-ignored except `.gitkeep`) |

## Requirements

Python 3.13 · Node 24 LTS (`.nvmrc`) · uv 0.13.x. Reference machine: Windows with Excel 365.

## Setup

```bash
# backend (hash-verified lock)
cd backend && uv venv --python 3.13 .venv
VIRTUAL_ENV=.venv uv pip install --require-hashes -r requirements-dev.lock
VIRTUAL_ENV=.venv uv pip install --no-deps -e . && cd ..
# frontend
npm ci
```

Windows: `scripts\windows\setup.ps1`, then `scripts\windows\dev.ps1`.

## Run

| Mode | Command | URL |
|---|---|---|
| Development | `scripts/dev.sh` (backend + Vite with `/api` proxy) | http://127.0.0.1:5173 |
| Local web (built UI served by the backend) | `npm run build && backend/.venv/bin/python -m app` (same launcher as `DataGuardExcel.exe`: free port, opens the browser with a one-time sign-in link; `--no-browser` prints it, `--port N` fixes the port) | printed link |
| Packaged folder (Phase 9) | `DataGuardExcel\DataGuardExcel.exe` from the release zip | opens the default browser automatically |

The backend only ever binds `127.0.0.1`. Interactive API docs (Swagger/ReDoc) are disabled because
they load assets from a CDN; the contract is at `/api/v1/openapi.json`.

## Quality gates (same as CI, `.github/workflows/ci.yml`)

```bash
cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/mypy && .venv/bin/lint-imports \
  && .venv/bin/python -m pytest && cd ..
backend/.venv/bin/python scripts/export_openapi.py --check
npm run lint && npm run typecheck && npm run test && npm run build
python3 scripts/check_offline_dist.py apps/web/dist
python3 scripts/check_licenses.py
```

## Package (Phase 9, `.github/workflows/package.yml`)

```powershell
# Windows (PowerShell 5.1 or 7): release\DataGuardExcel\ + release\DataGuardExcel-<ver>-win-x64.zip
scripts\windows\setup.ps1                 # once: backend\.venv + npm ci
scripts\windows\build_package.ps1         # npm build, PyInstaller onedir, Defender scan, zip, build-info.json
scripts\windows\smoke_package.ps1         # elevated: offline (firewall), Arabic path, single instance, stop
```

```bash
# Linux (validates the same spec; not a deliverable)
scripts/build_package.sh /tmp/release
unshare -rn sh -c 'ip link set lo up; backend/.venv/bin/python scripts/package_smoke.py \
  --package /tmp/release/DataGuardExcel --fixtures ~/.cache/e2e-fx --work /tmp/smoke'
DG_BIN=/tmp/release/DataGuardExcel/DataGuardExcel scripts/e2e/run.sh phase8   # browser E2E on the bundle
```

Data lives in `%LOCALAPPDATA%\DataGuardExcel\data` (never in the program folder).

Changing an API schema: edit the backend → `python scripts/export_openapi.py` → `npm run contracts:gen`.
