# DataGuard Excel — Backend

FastAPI + Python 3.13. Layered architecture (`docs/ARCHITECTURE.md` §4): `api → application → domain`,
with `infrastructure` behind domain interfaces. Layer rules are enforced by `import-linter` (`.importlinter`).

## Setup (exact, hash-verified)

```bash
cd backend
uv venv --python 3.13 .venv
uv pip install --require-hashes -r requirements-dev.lock   # VIRTUAL_ENV=.venv if not activated
uv pip install --no-deps -e .
```

`requirements.lock` (runtime) and `requirements-dev.lock` (runtime + dev tools) are generated with
`uv pip compile --universal --python-version 3.13 --generate-hashes` (add `--group dev` for the dev lock).
Never edit them by hand.

## Run

```bash
.venv/bin/python -m app          # always 127.0.0.1:8765 (DG_PORT to change the port)
```

`DG_HOST` cannot point anywhere except `127.0.0.1`; other values fail at startup (ADR-017).

## Quality gates

```bash
.venv/bin/ruff check app tests ../scripts
.venv/bin/ruff format --check app tests ../scripts
.venv/bin/mypy
.venv/bin/lint-imports
.venv/bin/python -m pytest          # runs with outbound sockets disabled (pytest-socket)
.venv/bin/python ../scripts/export_openapi.py --check
```
