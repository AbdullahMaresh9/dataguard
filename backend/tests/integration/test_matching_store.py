"""Matching storage: schema parity, crash recovery, current values, removed files."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.infrastructure.database.models import matching as matching_models
from app.infrastructure.database.models.workspace import WorkspaceBase
from app.main import create_app
from app.security.tokens import SessionAuthority
from tests.conftest import BASE_URL
from tests.fixtures import factory
from tests.support import API, create_ws, edit, import_file, revision, wait_job, worksheets, ws_root

MATCHING_TABLES = sorted(
    m.__tablename__
    for m in vars(matching_models).values()
    if isinstance(m, type) and hasattr(m, "__tablename__")
)
RULES = [
    {"sourceCol": 1, "targetCol": 2, "comparator": "identifier", "role": "primary", "weight": 3},
    {"sourceCol": 2, "targetCol": 1, "comparator": "token_sort", "role": "primary", "weight": 2},
]


def _db(settings: Settings, ws: str) -> sqlite3.Connection:
    return sqlite3.connect(ws_root(settings.data_dir, ws) / "workspace.db", isolation_level=None)


def _ok(r: Any, code: int = 200) -> Any:
    assert r.status_code == code, r.text
    return r.json()


def _setup(client: TestClient, tmp_path: Path) -> tuple[str, dict[str, Any], list[dict[str, Any]], str]:
    ws = create_ws(client)
    f = import_file(client, ws, factory.matching_pair(tmp_path / "m.xlsx"))
    sheets = worksheets(client, f["id"])
    body = {
        "name": "p",
        "sourceWorksheetId": sheets[0]["id"],
        "targetWorksheetId": sheets[1]["id"],
        "rules": RULES,
    }
    prof = _ok(client.post(f"{API}/workspaces/{ws}/matching/profiles", json=body), 201)
    return ws, f, sheets, prof["id"]


def _run(client: TestClient, ws: str, profile_id: str) -> dict[str, Any]:
    acc = _ok(client.post(f"{API}/workspaces/{ws}/matching/runs", json={"profileId": profile_id}), 202)
    assert wait_job(client, acc["jobId"])["status"] == "succeeded"
    run: dict[str, Any] = _ok(client.get(f"{API}/matching/runs/{acc['runId']}"))
    return run


def test_orm_matches_migration(client: TestClient, settings: Settings) -> None:
    ws = create_ws(client)
    _ok(client.post(f"{API}/workspaces/{ws}/open"))
    with _db(settings, ws) as con:
        for table in MATCHING_TABLES:
            cols = {row[1]: (row[3], row[5]) for row in con.execute(f"PRAGMA table_info({table})")}
            model = WorkspaceBase.metadata.tables[table]
            assert set(cols) == {c.name for c in model.columns}, table
            for c in model.columns:
                assert bool(cols[c.name][0]) == (not c.nullable) or c.primary_key, (table, c.name)
            fks = {(r[3], r[2]) for r in con.execute(f"PRAGMA foreign_key_list({table})")}
            orm_fks = {(fk.parent.name, fk.column.table.name) for fk in model.foreign_keys}
            assert fks == orm_fks, table
    assert len(MATCHING_TABLES) == 8  # + matching_templates (Phase 8.1)


def test_interrupted_run_fails_on_next_open(
    client: TestClient, settings: Settings, authority: SessionAuthority, tmp_path: Path
) -> None:
    ws, _, _, pid = _setup(client, tmp_path)
    run = _run(client, ws, pid)
    with _db(settings, ws) as con:  # as if the process died during the run
        con.execute("UPDATE matching_runs SET status='running', finished_at=NULL")
    with TestClient(create_app(settings, auth=authority), base_url=BASE_URL, follow_redirects=False) as c2:
        c2.get("/auth/bootstrap", params={"otp": authority.issue_otp()})
        c2.headers["X-DataGuard-CSRF"] = c2.cookies["dg_csrf"]
        c2.headers["Origin"] = BASE_URL
        _ok(c2.post(f"{API}/workspaces/{ws}/open"))
        got = _ok(c2.get(f"{API}/matching/runs/{run['id']}"))
        assert got["status"] == "failed" and got["stats"] == {"error": "interrupted"}


def test_runs_read_current_values(client: TestClient, tmp_path: Path) -> None:
    """A match reads the edited (current) values, not the imported ones; the stored group keeps
    record values for display and no operation is created by the run itself."""
    ws, _, sheets, pid = _setup(client, tmp_path)
    first = _run(client, ws, pid)
    right_sheet = sheets[1]["id"]  # row 11 "نور الهدى محمد" 4001: no counterpart
    edit(client, ws, right_sheet, 11, 2, {"t": "s", "raw": "1009"})  # now the ID of left row 10
    edit(client, ws, right_sheet, 11, 1, {"t": "s", "raw": "يوسف أحمد"})
    rev = revision(client, ws)
    second = _run(client, ws, pid)
    assert revision(client, ws) == rev
    assert second["stats"]["candidates"] == first["stats"]["candidates"] + 1
    groups = _ok(client.get(f"{API}/matching/runs/{second['id']}/groups", params={"limit": 500}))["items"]
    hit = [g for g in groups if g["best"]["left"]["row"] == 10]
    assert hit and hit[0]["best"]["right"]["row"] == 11 and hit[0]["classification"] == "exact"
    detail = _ok(client.get(f"{API}/matching/groups/{hit[0]['id']}"))
    right = next(r for r in detail["records"] if r["worksheetId"] == sheets[1]["id"])
    assert right["values"][1]["raw"] == "1009"


def test_removed_file_blocks_new_runs(client: TestClient, tmp_path: Path) -> None:
    ws, f, _, pid = _setup(client, tmp_path)
    run = _run(client, ws, pid)
    r = client.request(
        "DELETE", f"{API}/files/{f['id']}", json={"confirm": True}, headers={"If-Match": revision(client, ws)}
    )
    assert r.status_code == 200, r.text
    r = client.post(f"{API}/workspaces/{ws}/matching/runs", json={"profileId": pid})
    assert r.status_code == 404
    assert _ok(client.get(f"{API}/matching/runs/{run['id']}"))["status"] == "completed"  # still readable
