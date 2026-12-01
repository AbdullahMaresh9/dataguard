"""TEST F-prime (TESTING_STRATEGY.md §5): edit then undo, before and after a save, and restore-original.

(a) undo before saving: nothing reaches the file, records are back to the original;
(b) save, undo (compensation), save again: the restored cells are byte-identical to the original
    cells (values, styles, shared-string references), every row fingerprint matches the original;
(c) restore-original: the current version's sha256 equals the original's; the audit log holds
    every event (applied, undo, redo, saved, restored).
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from tests.fixtures import factory
from tests.integrity.test_preservation_save import fingerprints, manifest, row_cells, sheet_rows
from tests.support import (
    API,
    create_ws,
    current_version_file,
    edit,
    import_file,
    revision,
    rows,
    save,
    sha256,
    wait_job,
    worksheets,
)

pytestmark = pytest.mark.integrity
SHEET = "xl/worksheets/sheet1.xml"


def _undo(client: TestClient, ws: str, direction: str = "undo") -> dict[str, Any]:
    r = client.post(
        f"{API}/transactions/{direction}",
        json={"workspaceId": ws},
        headers={"If-Match": revision(client, ws)},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _file(client: TestClient, file_id: str) -> dict[str, Any]:
    data: dict[str, Any] = client.get(f"{API}/files/{file_id}").json()
    return data


def _part(path: Path, name: str) -> bytes:
    with zipfile.ZipFile(path) as zf:
        return zf.read(name)


def _edits(client: TestClient, ws: str, sheet_id: str) -> None:
    edit(client, ws, sheet_id, 2, 2, {"t": "s", "raw": "اسم بعد التعديل"})  # shared string → inline
    edit(client, ws, sheet_id, 3, 5, {"t": "n", "raw": "4321.5"})  # money style
    edit(client, ws, sheet_id, 4, 6, {"t": "d", "raw": "2030-12-31"})  # date style
    edit(client, ws, sheet_id, 5, 4, {"t": "z"})  # clear a styled text cell
    edit(client, ws, sheet_id, 6, 1, {"t": "s", "raw": "الطب"})  # text that exists in the sst


def test_f_a_undo_before_save_restores_records(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    before = rows(client, sheet["id"])
    _edits(client, ws, sheet["id"])
    assert _file(client, f["id"])["pendingChanges"] == 5
    for _ in range(5):
        step = _undo(client, ws)
        assert step["mode"] == "reverted" and step["direction"] == "undo"
    assert rows(client, sheet["id"]) == before  # every cell, style id and "edited" flag
    after = _file(client, f["id"])
    assert after["pendingChanges"] == 0 and after["currentVersion"]["versionNo"] == 1
    r = client.post(f"{API}/files/{f['id']}/save")
    assert r.status_code == 422 and r.json()["params"]["reason"] == "no_pending_changes"
    # redo brings the edits back as pending changes
    for _ in range(5):
        assert _undo(client, ws, "redo")["mode"] == "reverted"
    assert _file(client, f["id"])["pendingChanges"] == 5


def test_f_b_undo_after_save_restores_original_bytes(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    src = factory.normal_students(tmp_path / "s.xlsx")
    ws = create_ws(client)
    f = import_file(client, ws, src)
    sheet = worksheets(client, f["id"])[0]
    before = rows(client, sheet["id"])
    _edits(client, ws, sheet["id"])
    assert save(client, f["id"])["status"] == "succeeded"
    edited = current_version_file(settings.data_dir, ws, _file(client, f["id"]))
    assert _part(edited, SHEET) != _part(src, SHEET)
    for _ in range(5):
        step = _undo(client, ws)
        assert step["mode"] == "compensation" and step["compensationId"]
    assert _file(client, f["id"])["pendingChanges"] == 5
    assert save(client, f["id"])["status"] == "succeeded"
    out = current_version_file(settings.data_dir, ws, _file(client, f["id"]))
    assert _file(client, f["id"])["currentVersion"]["versionNo"] == 3
    # The worksheet part is byte-identical to the original again (no cell was inserted).
    assert _part(out, SHEET) == _part(src, SHEET)
    ra, rb = sheet_rows(_part(src, SHEET)), sheet_rows(_part(out, SHEET))
    for row in (2, 3, 4, 5, 6):
        assert row_cells(ra[row]) == row_cells(rb[row])
    m_src, m_out = manifest(src), manifest(out)
    assert fingerprints(m_src["sheets"][0]) == fingerprints(m_out["sheets"][0])
    assert fingerprints(m_src["sheets"][1]) == fingerprints(m_out["sheets"][1])
    # the grid shows the original values again
    now = rows(client, sheet["id"])
    assert [r["cells"] for r in now] == [r["cells"] for r in before]
    assert all(r["edited"] == [] for r in now)


def test_f_b_redo_after_undo_after_save(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 5, {"t": "n", "raw": "99"})
    assert save(client, f["id"])["status"] == "succeeded"
    assert _undo(client, ws)["mode"] == "compensation"
    # redo before saving the compensation simply drops it
    assert _undo(client, ws, "redo")["mode"] == "reverted"
    assert _file(client, f["id"])["pendingChanges"] == 0
    # undo, save, redo → a compensation in the other direction
    assert _undo(client, ws)["mode"] == "compensation"
    assert save(client, f["id"])["status"] == "succeeded"
    assert rows(client, sheet["id"], 2, 2)[0]["edited"] == []
    assert _undo(client, ws, "redo")["mode"] == "compensation"
    assert save(client, f["id"])["status"] == "succeeded"
    row = rows(client, sheet["id"], 2, 2)[0]
    assert row["cells"][4]["raw"] == "99" and row["edited"] == [5]


def test_f_b_formula_comes_back_as_formula(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.formulas(tmp_path / "f.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 4, {"t": "n", "raw": "5"})  # overwrite =B2*C2
    assert save(client, f["id"])["status"] == "succeeded"
    assert _undo(client, ws)["mode"] == "compensation"
    assert save(client, f["id"])["status"] == "succeeded"
    out = current_version_file(settings.data_dir, ws, _file(client, f["id"]))
    cell = row_cells(sheet_rows(_part(out, SHEET))[2])["D2"]
    assert b"<f>B2*C2</f>" in cell and b"<v>" not in cell  # cached result dropped: recalculated on load
    assert b'fullCalcOnLoad="1"' in _part(out, "xl/workbook.xml")
    current = rows(client, sheet["id"], 2, 2)[0]["cells"][3]
    assert current["t"] == "f" and current["formula"] == "B2*C2"


def test_f_c_restore_original(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    src = factory.normal_students(tmp_path / "s.xlsx")
    ws = create_ws(client)
    f = import_file(client, ws, src)
    sheet = worksheets(client, f["id"])[0]
    original_rows = rows(client, sheet["id"])
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "محفوظ"})
    assert save(client, f["id"])["status"] == "succeeded"
    edit(client, ws, sheet["id"], 3, 2, {"t": "s", "raw": "غير محفوظ"})
    preview = client.get(f"{API}/files/{f['id']}/restore-original").json()
    assert preview == {"editedCells": 2, "pendingChanges": 1, "versionNo": 2}
    r = client.post(
        f"{API}/files/{f['id']}/restore-original", json={}, headers={"If-Match": revision(client, ws)}
    )
    assert r.status_code == 409 and r.json()["code"] == "CONFIRMATION_REQUIRED"
    assert r.json()["params"]["editedCells"] == 2
    r = client.post(
        f"{API}/files/{f['id']}/restore-original",
        json={"confirm": True, "reason": "بداية جديدة"},
        headers={"If-Match": revision(client, ws)},
    )
    assert r.status_code == 202, r.text
    assert wait_job(client, r.json()["jobId"])["status"] == "succeeded"
    after = _file(client, f["id"])
    assert after["currentVersion"]["versionNo"] == 3 and after["pendingChanges"] == 0
    out = current_version_file(settings.data_dir, ws, after)
    assert sha256(out) == sha256(src) == after["currentVersion"]["sha256"] == f["sha256"]
    assert rows(client, sheet["id"]) == original_rows
    history = client.get(f"{API}/workspaces/{ws}/history").json()
    assert history["canUndo"] is False and history["canRedo"] is False  # history ends at a restore
    save_status = client.get(f"{API}/saves/{r.json()['saveId']}").json()
    assert save_status["state"] == "committed"
    events = [
        e["eventType"]
        for e in client.get(f"{API}/audit", params={"workspaceId": ws, "limit": 200}).json()["items"]
    ]
    for expected in ("operation.applied", "file.saved", "file.restored_original"):
        assert expected in events, (expected, events)
    # nothing left to restore
    r = client.post(
        f"{API}/files/{f['id']}/restore-original",
        json={"confirm": True},
        headers={"If-Match": revision(client, ws)},
    )
    assert r.status_code == 422 and r.json()["params"]["reason"] == "no_changes"


def test_f_audit_records_undo_and_redo(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "x"})
    _undo(client, ws)
    _undo(client, ws, "redo")
    items = client.get(f"{API}/audit", params={"workspaceId": ws, "limit": 200}).json()["items"]
    kinds = [e["eventType"] for e in items]
    assert "operation.undo" in kinds and "operation.redo" in kinds
    undo_event = next(e for e in items if e["eventType"] == "operation.undo")
    assert undo_event["location"] == "B2" and undo_event["rollbackStatus"] == "reverted"
