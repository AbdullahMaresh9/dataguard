"""Files, inspector, operations and save endpoints (API_CONTRACTS.md §5, §6, §10, §11)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from tests.fixtures import factory
from tests.support import (
    API,
    cell_set,
    create_ws,
    edit,
    import_file,
    record_uid,
    revision,
    rows,
    save,
    sha256,
    upload,
    wait_job,
    worksheets,
    ws_root,
)


def _db(settings: Settings, ws_id: str) -> sqlite3.Connection:
    return sqlite3.connect(ws_root(settings.data_dir, ws_id) / "workspace.db")


# ------------------------------------------------------------------ import
def test_import_xlsx_extracts_sheets_rows_and_header(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "students.xlsx"))
    assert f["status"] == "analyzed" and f["format"] == "xlsx" and f["compatibility"] == "full"
    assert f["sheetCount"] == 2 and f["currentVersion"]["versionNo"] == 1
    assert f["currentVersion"]["sha256"] == f["sha256"] == sha256(tmp_path / "students.xlsx")
    sheets = worksheets(client, f["id"])
    assert [s["name"] for s in sheets] == ["الطلاب", "ملاحظات"]  # original order
    main = sheets[0]
    assert main["isRtl"] and main["headerRow"] == 1 and main["dataFirstRow"] == 2
    assert main["features"]["frozenPane"] is not None
    detail = client.get(f"{API}/worksheets/{main['id']}").json()
    headers = [c["header"] for c in detail["columns"]]
    assert headers[:2] == list(factory.HEADERS[:2])
    first = rows(client, main["id"], 2, 2)[0]
    assert first["cells"][0] == {
        "t": "s",
        "raw": factory.STUDENTS[0][0],
        "styleId": first["cells"][0]["styleId"],
    }
    assert first["cells"][5]["t"] == "d" and first["cells"][5]["raw"].startswith("20")


def test_duplicate_upload_is_reported_not_reimported(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    path = factory.normal_students(tmp_path / "a.xlsx")
    first = import_file(client, ws, path)
    r = upload(client, ws, path, names=["copy.xlsx"])
    assert r.status_code == 202
    body = r.json()
    assert body["jobId"] is None and body["files"][0]["duplicateOf"] == first["id"]
    listed = client.get(f"{API}/workspaces/{ws}/files").json()["items"]
    assert len(listed) == 1
    history = client.get(f"{API}/files/{first['id']}/history").json()
    assert [h["action"] for h in history] == ["import", "duplicate_detected"]


MALICIOUS = [
    ("malicious_zip_bomb.xlsx", 422, "UNSAFE_ARCHIVE", "ratio"),
    ("malicious_traversal.xlsx", 422, "UNSAFE_ARCHIVE", "part_name"),
    ("malicious_xxe.xlsx", 422, "UNSAFE_ARCHIVE", "dtd"),
    ("malicious_encrypted.xlsx", 415, "UNSUPPORTED_FORMAT", "encrypted"),
    ("malicious_fake_extension.xlsx", 415, "UNSUPPORTED_FORMAT", "unknown"),
    ("unsupported_strict.xlsx", 415, "UNSUPPORTED_FORMAT", "strict"),
    ("unsupported_xlsb.xlsx", 415, "UNSUPPORTED_FORMAT", "xlsb"),
    ("unsupported_ods.xlsx", 415, "UNSUPPORTED_FORMAT", "ods"),
    ("corrupt_truncated.xlsx", 422, "CORRUPT_FILE", "bad_zip"),
]


@pytest.mark.parametrize(("name", "status", "code", "reason"), MALICIOUS)
def test_malicious_and_unsupported_files_rejected(
    client: TestClient, settings: Settings, tmp_path: Path, name: str, status: int, code: str, reason: str
) -> None:
    ws = create_ws(client)
    path = factory.BUILDERS[name](tmp_path / name)
    r = upload(client, ws, path)
    assert r.status_code == status, r.text
    problem = r.json()
    assert problem["code"] == code and problem["params"]["reason"] == reason
    assert problem["messageKey"].startswith("errors.file.")
    root = ws_root(settings.data_dir, ws)
    assert (
        not list((root / "vault" / "originals").glob("*"))
        if (root / "vault" / "originals").exists()
        else True
    )
    assert not [p for p in (root / "staging").iterdir() if p.is_file()]
    assert client.get(f"{API}/workspaces/{ws}/files").json()["items"] == []
    with _db(settings, ws) as con:
        events = [r[0] for r in con.execute("SELECT event_type FROM audit_logs ORDER BY seq")]
    assert events[-1] == "file.rejected"


def test_batch_upload_reports_rejections_per_file(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    good = factory.formulas(tmp_path / "good.xlsx")
    bad = factory.BUILDERS["malicious_zip_bomb.xlsx"](tmp_path / "bomb.xlsx")
    r = upload(client, ws, good, bad)
    assert r.status_code == 202
    body = r.json()
    assert [f["displayName"] for f in body["files"]] == ["good.xlsx"]
    assert body["rejected"][0]["filename"] == "bomb.xlsx" and body["rejected"][0]["code"] == "UNSAFE_ARCHIVE"
    assert wait_job(client, body["jobId"])["status"] == "succeeded"


def test_corrupt_xml_fails_analysis_with_reason_and_retry_by_reupload(
    client: TestClient, tmp_path: Path
) -> None:
    ws = create_ws(client)
    path = factory.BUILDERS["corrupt_invalid_xml.xlsx"](tmp_path / "broken.xlsx")
    r = upload(client, ws, path)
    assert r.status_code == 202
    wait_job(client, r.json()["jobId"])
    f = client.get(f"{API}/files/{r.json()['files'][0]['id']}").json()
    assert f["status"] == "failed" and f["error"]["code"] == "CORRUPT_FILE"
    again = upload(client, ws, path).json()
    assert again["files"][0]["duplicateOf"] == f["id"] and again["jobId"] is not None  # retried


@pytest.mark.parametrize(
    "name", ["csv_utf8.csv", "csv_utf8_bom.csv", "csv_utf16le.csv", "csv_cp1256.csv", "csv_semicolon_lf.csv"]
)
def test_csv_import(client: TestClient, tmp_path: Path, name: str) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.BUILDERS[name](tmp_path / name))
    assert f["format"] == "csv" and f["status"] == "analyzed" and f["compatibility"] == "full"
    sheet = worksheets(client, f["id"])[0]
    assert sheet["kind"] == "csv" and sheet["headerRow"] == 1
    data = rows(client, sheet["id"])
    assert data[1]["cells"][0] == {"t": "s", "raw": "00123"}  # leading zeros kept, text only
    assert data[2]["cells"][0]["raw"] == "12345678901234567890"
    assert "\n" in data[2]["cells"][3]["raw"]


def test_xlsm_import_detects_vba(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.macro_xlsm(tmp_path / "m.xlsm", tmp_path))
    assert f["format"] == "xlsm"
    risk = client.get(f"{API}/workbooks/{f['id']}/risk").json()
    assert "VBA" in [x["feature"] for x in risk["features"]]


def test_risk_and_manifest_endpoints(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.tables_filters(tmp_path / "t.xlsx"))
    risk = client.get(f"{API}/workbooks/{f['id']}/risk").json()
    assert risk["overall"] == "WARN" and risk["compatibility"] == "limited"
    codes = {x["feature"]: x["cellEdit"] for x in risk["features"]}
    assert codes["PROTECTED"] == "WARN" and codes["TABLES"] == "OK"
    manifest = client.get(f"{API}/workbooks/{f['id']}/manifest").json()
    assert manifest["versionNo"] == 1 and manifest["sheetCount"] == 2


def test_remove_requires_confirmation_and_if_match(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.formulas(tmp_path / "f.xlsx"))
    r = client.request("DELETE", f"{API}/files/{f['id']}", json={"confirm": True})
    assert r.status_code == 428
    r = client.request(
        "DELETE", f"{API}/files/{f['id']}", json={}, headers={"If-Match": revision(client, ws)}
    )
    assert r.status_code == 409 and r.json()["code"] == "CONFIRMATION_REQUIRED"
    r = client.request(
        "DELETE", f"{API}/files/{f['id']}", json={"confirm": True}, headers={"If-Match": revision(client, ws)}
    )
    assert r.status_code == 200 and r.json()["status"] == "removed"
    vault = ws_root(settings.data_dir, ws) / "vault" / "originals" / f"{f['sha256']}.xlsx"
    assert vault.exists() and sha256(vault) == f["sha256"]  # the original is never deleted
    assert client.get(f"{API}/workspaces/{ws}/files").json()["items"] == []
    # importing it again after removal creates a new file entry
    again = import_file(client, ws, tmp_path / "f.xlsx")
    assert again["id"] != f["id"]


def test_header_override_reanalyses(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.merged_hidden(tmp_path / "m.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    r = client.put(
        f"{API}/worksheets/{sheet['id']}/header",
        json={"headerRow": 2},
        headers={"If-Match": revision(client, ws)},
    )
    assert r.status_code == 202
    assert wait_job(client, r.json()["jobId"])["status"] == "succeeded"
    sheet2 = worksheets(client, f["id"])[0]
    assert sheet2["headerRow"] == 2 and sheet2["dataFirstRow"] == 3


# ------------------------------------------------------------------ operations
def test_cell_set_risks_blocked_and_confirmation(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.merged_hidden(tmp_path / "m.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    uid = record_uid(client, sheet["id"], 1)
    r = cell_set(client, ws, [(uid, 2, {"t": "s", "raw": "x"})])  # B1 lies inside merge A1:C1
    assert r.status_code == 409 and r.json()["code"] == "PRESERVATION_RISK_BLOCKED"
    assert r.json()["params"]["risks"][0]["code"] == "MERGED_CELL"

    g = import_file(client, ws, factory.formulas(tmp_path / "f.xlsx"))
    data = worksheets(client, g["id"])[0]
    uid = record_uid(client, data["id"], 2)
    r = cell_set(client, ws, [(uid, 4, {"t": "n", "raw": "5"})])  # D2 holds a formula
    assert r.status_code == 409 and r.json()["code"] == "CONFIRMATION_REQUIRED"
    assert {x["code"] for x in r.json()["params"]["risks"]} == {"FORMULA_OVERWRITTEN"}
    r = cell_set(client, ws, [(uid, 4, {"t": "n", "raw": "5"})], ack=["FORMULA_OVERWRITTEN"])
    assert r.status_code == 200 and r.json()["status"] == "applied" and r.json()["approval"] == "approved"


def test_cell_set_validation_and_concurrency(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    uid = record_uid(client, sheet["id"], 2)
    assert cell_set(client, ws, [(uid, 5, {"t": "n", "raw": "12,5"})]).status_code == 422
    assert cell_set(client, ws, [(uid, 6, {"t": "d", "raw": "not a date"})]).status_code == 422
    stale = revision(client, ws)
    ok = cell_set(client, ws, [(uid, 2, {"t": "s", "raw": "اسم جديد"})], if_match=stale)
    assert ok.status_code == 200
    again = cell_set(client, ws, [(uid, 2, {"t": "s", "raw": "آخر"})], if_match=stale)
    assert again.status_code == 412  # TEST N
    no_header = client.post(
        f"{API}/operations",
        json={
            "workspaceId": ws,
            "type": "cell_set",
            "items": [{"recordUid": uid, "col": 2, "newValue": {"t": "z"}}],
        },
    )
    assert no_header.status_code == 428
    cell = client.get(f"{API}/worksheets/{sheet['id']}/cells/B2").json()
    assert cell["edited"] and cell["current"]["raw"] == "اسم جديد"
    assert cell["original"]["raw"] == factory.STUDENTS[0][1]
    assert client.get(f"{API}/files/{f['id']}").json()["pendingChanges"] == 1


def test_save_requires_pending_changes(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.formulas(tmp_path / "f.xlsx"))
    r = client.post(f"{API}/files/{f['id']}/save")
    assert r.status_code == 422 and r.json()["params"]["reason"] == "no_pending_changes"


def test_save_creates_next_version_and_reports_status(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "علي حسن"})
    job = save(client, f["id"])
    assert job["status"] == "succeeded" and job["result"]["versionNo"] == 2
    status = client.get(f"{API}/saves/{job['saveId']}").json()
    assert status["state"] == "committed" and status["verification"]["passed"] is True
    after = client.get(f"{API}/files/{f['id']}").json()
    assert after["pendingChanges"] == 0 and after["currentVersion"]["versionNo"] == 2


def test_shutdown_refused_while_saving(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    container = client.app.state.container  # type: ignore[attr-defined]
    monkeypatch.setattr(container.saves, "active_count", lambda: 1)
    r = client.post(f"{API}/system/shutdown")
    assert r.status_code == 409 and r.json()["code"] == "SAVE_IN_PROGRESS"


def test_unknown_ids_are_404(client: TestClient) -> None:
    create_ws(client)
    for path in (
        "/files/nope",
        "/workbooks/nope/risk",
        "/worksheets/nope",
        "/saves/nope",
        "/operations/nope",
    ):
        assert client.get(f"{API}{path}").status_code == 404, path
