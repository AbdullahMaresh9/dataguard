"""Quality storage: schema parity, crash recovery of runs, restore-original, cancellation, scope."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.application.use_cases.quality_common import run_job
from app.core.config import Settings
from app.domain.entities.quality import RunScope
from app.domain.errors import JobCancelledError
from app.domain.interfaces.ports import JobContext
from app.infrastructure.database.models import quality as quality_models
from app.infrastructure.database.models.workspace import WorkspaceBase
from app.main import create_app
from app.security.tokens import SessionAuthority
from tests.conftest import BASE_URL
from tests.fixtures import factory
from tests.support import API, create_ws, edit, import_file, revision, wait_job, worksheets, ws_root

QUALITY_TABLES = sorted(
    m.__tablename__
    for m in vars(quality_models).values()
    if isinstance(m, type) and hasattr(m, "__tablename__")
)


def _db(settings: Settings, ws: str) -> sqlite3.Connection:
    return sqlite3.connect(ws_root(settings.data_dir, ws) / "workspace.db")


def _ok(r: Any, code: int = 200) -> Any:
    assert r.status_code == code, r.text
    return r.json()


def test_orm_matches_migration(client: TestClient, settings: Settings) -> None:
    ws = create_ws(client)
    _ok(client.post(f"{API}/workspaces/{ws}/open"))
    with _db(settings, ws) as con:
        for table in QUALITY_TABLES:
            cols = {row[1]: (row[3], row[5]) for row in con.execute(f"PRAGMA table_info({table})")}
            model = WorkspaceBase.metadata.tables[table]
            assert set(cols) == {c.name for c in model.columns}, table
            for c in model.columns:
                assert bool(cols[c.name][0]) == (not c.nullable) or c.primary_key, (table, c.name)
            fks = {(r[3], r[2]) for r in con.execute(f"PRAGMA foreign_key_list({table})")}
            orm_fks = {(fk.parent.name, fk.column.table.name) for fk in model.foreign_keys}
            assert fks == orm_fks, table
    assert len(QUALITY_TABLES) == 10


def test_interrupted_runs_fail_on_next_open(
    client: TestClient, settings: Settings, authority: SessionAuthority, tmp_path: Path
) -> None:
    ws = create_ws(client)
    import_file(client, ws, factory.dirty_quality(tmp_path / "d.xlsx"))
    profile = _ok(client.get(f"{API}/workspaces/{ws}/validation/profiles"))["items"][0]
    acc = _ok(client.post(f"{API}/workspaces/{ws}/validation/runs", json={"profileId": profile["id"]}), 202)
    wait_job(client, acc["jobId"])
    with _db(settings, ws) as con:  # as if the process died during the run
        con.execute("UPDATE validation_runs SET status='running', finished_at=NULL")
    with TestClient(create_app(settings, auth=authority), base_url=BASE_URL, follow_redirects=False) as c2:
        c2.get("/auth/bootstrap", params={"otp": authority.issue_otp()})
        c2.headers["X-DataGuard-CSRF"] = c2.cookies["dg_csrf"]
        c2.headers["Origin"] = BASE_URL
        _ok(c2.post(f"{API}/workspaces/{ws}/open"))
        run = _ok(c2.get(f"{API}/validation/runs/{acc['runId']}"))
        assert run["status"] == "failed" and run["stats"] == {"error": "interrupted"}


def test_restore_original_reverts_applied_proposals(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.dirty_quality(tmp_path / "d.xlsx"))
    profile = _ok(client.get(f"{API}/workspaces/{ws}/cleaning/profiles"))["items"][0]
    acc = _ok(client.post(f"{API}/workspaces/{ws}/cleaning/runs", json={"profileId": profile["id"]}), 202)
    wait_job(client, acc["jobId"])
    url = f"{API}/cleaning/runs/{acc['runId']}"
    _ok(client.post(f"{url}/decisions", json={"approveAll": {}}))
    applied = _ok(client.post(f"{url}/apply", json={}, headers={"If-Match": revision(client, ws)}))["applied"]
    r = client.post(
        f"{API}/files/{f['id']}/restore-original",
        json={"confirm": True},
        headers={"If-Match": revision(client, ws)},
    )
    assert r.status_code == 202, r.text
    assert wait_job(client, r.json()["jobId"])["status"] == "succeeded"
    props = _ok(client.get(f"{url}/proposals", params={"limit": 500}))["items"]
    assert len(props) == applied and {p["status"] for p in props} == {"reverted"}


def test_cancelled_and_failed_runs_follow_the_job(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    import_file(client, ws, factory.dirty_quality(tmp_path / "d.xlsx"))
    container = client.app.state.container  # type: ignore[attr-defined]
    quality = container.validation._quality
    for exc, expected in ((JobCancelledError(), "cancelled"), (RuntimeError("boom"), "failed")):
        run = quality.create_run(ws, "validation", None, {"name": "x"}, RunScope())

        def body(_ctx: JobContext, error: BaseException = exc) -> dict[str, Any]:
            raise error

        job = run_job(container._jobs, quality, ws, "validation", run, body)
        wait_job(client, job.id)
        assert quality.get_run(ws, "validation", run.id).status.value == expected


def test_superseding_is_per_worksheet_set(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    a = import_file(client, ws, factory.dirty_quality(tmp_path / "a.xlsx"))
    b = import_file(client, ws, factory.normal_students(tmp_path / "b.xlsx"))
    profile = _ok(client.get(f"{API}/workspaces/{ws}/validation/profiles"))["items"][0]

    def run(file_id: str | None) -> str:
        scope = {"fileIds": [file_id]} if file_id else {}
        acc = _ok(
            client.post(
                f"{API}/workspaces/{ws}/validation/runs", json={"profileId": profile["id"], "scope": scope}
            ),
            202,
        )
        wait_job(client, acc["jobId"])
        run_id: str = acc["runId"]
        return run_id

    ra = run(a["id"])
    rb = run(b["id"])
    assert _ok(client.get(f"{API}/validation/runs/{ra}"))["status"] == "completed"  # different file
    rall = run(None)
    for rid in (ra, rb):
        assert _ok(client.get(f"{API}/validation/runs/{rid}"))["status"] == "superseded"
    assert set(_ok(client.get(f"{API}/validation/runs/{rall}"))["scope"]["fileIds"]) == {a["id"], b["id"]}
    runs = _ok(client.get(f"{API}/workspaces/{ws}/validation/runs"))["items"]
    assert [r["id"] for r in runs][:3] == [rall, rb, ra]


def test_empty_scope_and_unknown_profile(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    profile = _ok(client.get(f"{API}/workspaces/{ws}/validation/profiles"))["items"][0]
    r = client.post(f"{API}/workspaces/{ws}/validation/runs", json={"profileId": profile["id"]})
    assert r.status_code == 422 and r.json()["params"]["reason"] == "empty"
    r = client.post(f"{API}/workspaces/{ws}/validation/runs", json={"profileId": "01NOPE"})
    assert r.status_code == 404


@pytest.mark.parametrize("kind", ["validation", "cleaning"])
def test_edit_on_header_row_is_outside_scope(client: TestClient, tmp_path: Path, kind: str) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.dirty_quality(tmp_path / "d.xlsx"))
    sh = worksheets(client, f["id"])[0]["id"]
    edit(client, ws, sh, 1, 2, {"t": "s", "raw": "  الاسم  "})
    profile = _ok(client.get(f"{API}/workspaces/{ws}/{kind}/profiles"))["items"][0]
    acc = _ok(client.post(f"{API}/workspaces/{ws}/{kind}/runs", json={"profileId": profile["id"]}), 202)
    wait_job(client, acc["jobId"])
    path = "issues" if kind == "validation" else "proposals"
    items = _ok(client.get(f"{API}/{kind}/runs/{acc['runId']}/{path}", params={"limit": 500}))["items"]
    assert all(i["location"]["row"] != 1 for i in items)
