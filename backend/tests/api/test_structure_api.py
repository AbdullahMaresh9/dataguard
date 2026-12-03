"""Delete whole rows / columns (Phase 8.1, ADR-036 amended): preview, block, apply, undo, restore."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
import pytest
from fastapi.testclient import TestClient

from tests.fixtures import factory
from tests.support import (
    API,
    create_ws,
    current_version_file,
    edit,
    import_file,
    revision,
    wait_job,
    worksheets,
)


@pytest.fixture
def form(client: TestClient, tmp_path: Path) -> dict[str, Any]:
    ws = create_ws(client)
    f = import_file(client, ws, factory.registration_form(tmp_path / "نموذج تسجيل.xlsx"))
    sh = worksheets(client, f["id"])[0]
    return {"ws": ws, "file": f, "id": sh["id"]}


def _rows(client: TestClient, sheet_id: str) -> list[dict[str, Any]]:
    v = client.post(f"{API}/worksheets/{sheet_id}/views", json={}).json()
    r = client.get(f"{API}/worksheets/{sheet_id}/views/{v['viewId']}/rows", params={"start": 0, "end": 100})
    rows: list[dict[str, Any]] = r.json()["rows"]
    return rows


def _raw(row: dict[str, Any], col: int) -> str:
    cells = row["cells"]
    return str(cells[col - 1].get("raw", "")) if col - 1 < len(cells) else ""


def _preview(client: TestClient, form: dict[str, Any], axis: str, indexes: list[int]) -> dict[str, Any]:
    r = client.post(
        f"{API}/files/{form['file']['id']}/structure/preview",
        json={"worksheetId": form["id"], "axis": axis, "indexes": indexes},
    )
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def _apply(client: TestClient, form: dict[str, Any], axis: str, indexes: list[int]) -> dict[str, Any]:
    r = client.post(
        f"{API}/files/{form['file']['id']}/structure/delete",
        json={"worksheetId": form["id"], "axis": axis, "indexes": indexes, "confirm": True},
        headers={"If-Match": revision(client, form["ws"])},
    )
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["jobId"])
    assert job["status"] == "succeeded", job
    return job


def _file(client: TestClient, file_id: str) -> dict[str, Any]:
    data: dict[str, Any] = client.get(f"{API}/files/{file_id}").json()
    return data


def _sheet(data_dir: Path, client: TestClient, form: dict[str, Any]) -> Any:
    path = current_version_file(data_dir, form["ws"], _file(client, form["file"]["id"]))
    with path.open("rb") as fh:
        return openpyxl.load_workbook(fh).worksheets[0]


def test_preview_row_delete_lists_values_and_shifts(client: TestClient, form: dict[str, Any]) -> None:
    p = _preview(client, form, "row", [4])
    assert p["blockers"] == [] and p["canApply"] is True, p
    assert p["removed"]["records"] == 1 and p["removed"]["nonEmptyCells"] == 7
    assert p["removed"]["samples"][0]["index"] == 4
    assert "فاطمة عبدالله صالح ناصر" in p["removed"]["samples"][0]["values"]
    assert {w["code"] for w in p["warnings"]} == {"STRUCT_VALUES_REMOVED"}
    assert p["adjustments"]["rowsRemoved"] == 1


def test_delete_row_then_undo(client: TestClient, form: dict[str, Any], settings: Any) -> None:
    before = _rows(client, form["id"])
    assert len(before) == 7
    r = client.post(
        f"{API}/files/{form['file']['id']}/structure/delete",
        json={"worksheetId": form["id"], "axis": "row", "indexes": [4]},
        headers={"If-Match": revision(client, form["ws"])},
    )
    assert r.status_code == 409 and r.json()["code"] == "CONFIRMATION_REQUIRED"
    _apply(client, form, "row", [4])
    after = _rows(client, form["id"])
    assert [x["row"] for x in after] == [1, 2, 3, 4, 5, 6]
    assert [_raw(x, 2) for x in after[2:]] == [r[1] for r in factory.FORM_ROWS if r[0] != "2"]
    sh = _sheet(settings.data_dir, client, form)
    assert sh["B4"].value == "خالد سعيد أحمد يحيى" and sh.max_row == 6
    assert sh.auto_filter.ref == "A2:G6"
    assert [str(r) for r in sh.merged_cells.ranges] == ["A1:G1"]
    assert _file(client, form["file"]["id"])["currentVersion"]["versionNo"] == 2
    # search finds survivors at their new rows, never the deleted record
    hits = client.post(f"{API}/worksheets/{form['id']}/search", json={"q": "مريم"}).json()["items"]
    assert [h["row"] for h in hits] == [5]
    assert client.post(f"{API}/worksheets/{form['id']}/search", json={"q": "فاطمة"}).json()["items"] == []
    last = client.get(f"{API}/files/{form['file']['id']}/structure/last").json()
    assert last["undoable"] is True and last["axis"] == "row" and last["indexes"] == [4]
    r = client.post(
        f"{API}/files/{form['file']['id']}/structure/undo",
        json={"editId": last["id"]},
        headers={"If-Match": revision(client, form["ws"])},
    )
    assert r.status_code == 202, r.text
    assert wait_job(client, r.json()["jobId"])["status"] == "succeeded"
    restored = _rows(client, form["id"])
    assert [(x["row"], _raw(x, 2)) for x in restored] == [(x["row"], _raw(x, 2)) for x in before]
    sh = _sheet(settings.data_dir, client, form)
    assert sh["B4"].value == "فاطمة عبدالله صالح ناصر" and sh.max_row == 7
    assert client.get(f"{API}/files/{form['file']['id']}/structure/last").json()["undoable"] is False


def test_delete_column_shifts_values_and_metadata(
    client: TestClient, form: dict[str, Any], settings: Any
) -> None:
    p = _preview(client, form, "col", [3])
    assert p["removed"]["headers"] == ["رقم الهوية"] and p["removed"]["samples"][0]["values"][0] == "01010101"
    _apply(client, form, "col", [3])
    rows = _rows(client, form["id"])
    assert _raw(rows[1], 3) == "رقم الجوال" and _raw(rows[2], 3) == "771234567"
    cols = client.get(f"{API}/worksheets/{form['id']}").json()["columns"]
    assert [c["index"] for c in cols] == list(range(1, len(cols) + 1))
    assert "رقم الهوية" not in [c.get("header") for c in cols] and "رقم الجوال" in [
        c.get("header") for c in cols
    ]
    sh = _sheet(settings.data_dir, client, form)
    assert sh["C3"].value == "771234567" and sh.max_column == 6
    assert sh.auto_filter.ref == "A2:F7"
    assert [str(r) for r in sh.merged_cells.ranges] == ["A1:F1"]
    dv = sh.data_validations.dataValidation[0]
    assert str(dv.sqref) == "E3:E201"
    cf = list(sh.conditional_formatting)
    assert str(cf[0].sqref) == "F3:F201"


def test_blocked_by_formulas_and_unsaved_changes(
    client: TestClient, tmp_path: Path, form: dict[str, Any]
) -> None:
    ws = create_ws(client, "F")
    f = import_file(client, ws, factory.formulas(tmp_path / "f.xlsx"))
    sh = worksheets(client, f["id"])[0]
    p = client.post(
        f"{API}/files/{f['id']}/structure/preview",
        json={"worksheetId": sh["id"], "axis": "row", "indexes": [2]},
    ).json()
    assert p["canApply"] is False and "STRUCT_FORMULAS" in {b["code"] for b in p["blockers"]}
    r = client.post(
        f"{API}/files/{f['id']}/structure/delete",
        json={"worksheetId": sh["id"], "axis": "row", "indexes": [2], "confirm": True},
        headers={"If-Match": revision(client, ws)},
    )
    assert r.status_code == 409 and r.json()["code"] == "PRESERVATION_RISK_BLOCKED"
    edit(client, form["ws"], form["id"], 3, 7, {"t": "s", "raw": "x"})
    p = _preview(client, form, "row", [5])
    assert [b["code"] for b in p["blockers"]] == ["STRUCT_UNSAVED"]


def test_invalid_indexes_rejected(client: TestClient, form: dict[str, Any]) -> None:
    for body in (
        {"axis": "row", "indexes": [0]},
        {"axis": "col", "indexes": [20000]},
        {"axis": "x", "indexes": [1]},
    ):
        r = client.post(
            f"{API}/files/{form['file']['id']}/structure/preview", json={"worksheetId": form["id"], **body}
        )
        assert r.status_code == 422, body


def test_restore_original_reverts_deletions(client: TestClient, form: dict[str, Any], settings: Any) -> None:
    before = _rows(client, form["id"])
    _apply(client, form, "row", [3, 5])
    _apply(client, form, "col", [2])
    assert len(_rows(client, form["id"])) == 5
    r = client.post(
        f"{API}/files/{form['file']['id']}/restore-original",
        json={"confirm": True},
        headers={"If-Match": revision(client, form["ws"])},
    )
    assert r.status_code == 202, r.text
    assert wait_job(client, r.json()["jobId"])["status"] == "succeeded"
    after = _rows(client, form["id"])
    assert [(x["row"], [_raw(x, c) for c in range(1, 8)]) for x in after] == [
        (x["row"], [_raw(x, c) for c in range(1, 8)]) for x in before
    ]


def test_row_delete_marks_matching_results_stale(client: TestClient, form: dict[str, Any]) -> None:
    rules = [{"sourceCol": 2, "targetCol": 2, "comparator": "token_sort", "role": "primary"}]
    body = {"name": "تكرار", "sourceWorksheetId": form["id"], "rules": rules}
    p = client.post(f"{API}/workspaces/{form['ws']}/matching/profiles", json=body).json()
    acc = client.post(f"{API}/workspaces/{form['ws']}/matching/runs", json={"profileId": p["id"]}).json()
    assert wait_job(client, acc["jobId"])["status"] == "succeeded"
    assert client.get(f"{API}/matching/runs/{acc['runId']}").json()["stale"] is False
    _apply(client, form, "row", [4])
    run = client.get(f"{API}/matching/runs/{acc['runId']}").json()
    assert run["stale"] is True and run["staleReasons"] == ["structure"]


def test_column_with_its_own_conditional_format_is_deleted(
    client: TestClient, form: dict[str, Any], settings: Any
) -> None:
    """G holds a no_blanks rule over G3:G201 only: deleting G drops the rule (as Excel does)."""
    p = _preview(client, form, "col", [7])
    assert p["canApply"] is True and p["blockers"] == [], p
    assert p["adjustments"]["conditionalFormattingRemoved"] == 1
    _apply(client, form, "col", [7])
    sh = _sheet(settings.data_dir, client, form)
    assert sh.max_column == 6 and len(list(sh.conditional_formatting)) == 0
    assert [str(r) for r in sh.merged_cells.ranges] == ["A1:F1"]
