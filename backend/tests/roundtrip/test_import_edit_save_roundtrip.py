"""Round trip (TESTING_STRATEGY.md §5): import → edit one cell → save → re-import the saved version.

Every cell of every sheet read back from the saved file equals the original reading, except the
edited cell, which holds exactly the new value. This catches decoder/writer asymmetries (dates,
1904 system, long numbers, inline vs shared strings, CSV dialects) end to end through the API.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from tests.fixtures import factory
from tests.support import (
    API,
    cell_set,
    create_ws,
    current_version_file,
    import_file,
    record_uid,
    save,
    worksheets,
)

BLOCK = 500

FIXTURES = [
    "normal_students.xlsx",
    "formulas.xlsx",
    "long_numbers.xlsx",
    "dates_mixed.xlsx",
    "excel_like.xlsx",
    "tables_filters.xlsx",
    "merged_hidden.xlsx",
    "csv_utf8.csv",
    "csv_utf8_bom.csv",
    "csv_utf16le.csv",
    "csv_cp1256.csv",
    "csv_semicolon_lf.csv",
]


def read_all(client: TestClient, file_id: str) -> dict[str, dict[int, list[Any]]]:
    out: dict[str, dict[int, list[Any]]] = {}
    for ws in worksheets(client, file_id):
        sheet: dict[int, list[Any]] = {}
        start = 1
        while start <= max(ws["maxRow"], 1):
            r = client.get(
                f"{API}/worksheets/{ws['id']}/rows", params={"startRow": start, "endRow": start + BLOCK - 1}
            )
            assert r.status_code == 200, r.text
            for row in r.json()["rows"]:
                sheet[row["row"]] = row["cells"]
            start += BLOCK
        out[ws["name"]] = sheet
    return out


def pick_target(client: TestClient, ws_id: str, file_id: str) -> tuple[dict[str, Any], int, int, str]:
    """From the last data row upwards: the first plain text/number cell the edit rules accept."""
    for ws in worksheets(client, file_id):
        if not ws["editable"] or ws["dataLastRow"] is None:
            continue
        sheet_rows = read_all(client, file_id)[ws["name"]]
        for row in range(ws["dataLastRow"], ws["dataFirstRow"] - 1, -1):
            cells = sheet_rows.get(row) or []
            for col, cell in enumerate(cells, start=1):
                if cell is None or cell.get("t") not in ("s", "n"):
                    continue
                uid = record_uid(client, ws["id"], row)
                r = cell_set(client, ws_id, [(uid, col, {"t": "s", "raw": "x"})])
                if r.status_code == 200 or r.json()["code"] == "CONFIRMATION_REQUIRED":
                    return ws, row, col, uid
    raise AssertionError("no editable cell found")


@pytest.mark.parametrize("name", FIXTURES)
def test_roundtrip_preserves_every_unedited_cell(
    name: str, client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    src = factory.BUILDERS[name](tmp_path / name)
    ws_id = create_ws(client)
    original = import_file(client, ws_id, src)
    before = read_all(client, original["id"])
    sheet, row, col, uid = pick_target(client, ws_id, original["id"])
    new_value = {"t": "s", "raw": "قيمة معدلة \u2014 Edited"}
    r = cell_set(client, ws_id, [(uid, col, new_value)])
    if r.status_code == 409:
        codes = sorted({x["code"] for x in r.json()["params"]["risks"]})
        r = cell_set(client, ws_id, [(uid, col, new_value)], ack=codes)
    assert r.status_code == 200, r.text
    job = save(client, original["id"])
    assert job["status"] == "succeeded", job

    saved = client.get(f"{API}/files/{original['id']}").json()
    saved_path = current_version_file(settings.data_dir, ws_id, saved)
    (tmp_path / "rt").mkdir()
    copy = tmp_path / "rt" / name  # same name: CSV sheet names derive from the file name
    copy.write_bytes(saved_path.read_bytes())
    reimported = import_file(client, create_ws(client, "RT"), copy)
    after = read_all(client, reimported["id"])

    assert after.keys() == before.keys()
    for sheet_name, rows_before in before.items():
        rows_after = after[sheet_name]
        assert rows_after.keys() == rows_before.keys(), sheet_name
        for r_no, cells in rows_before.items():
            expected = list(cells)
            if sheet_name == sheet["name"] and r_no == row:
                while len(expected) < col:
                    expected.append(None)
                got = rows_after[r_no][col - 1]
                assert got is not None and (got["t"], got["raw"]) == ("s", new_value["raw"])
                expected[col - 1] = rows_after[r_no][col - 1]
            assert rows_after[r_no] == expected, (sheet_name, r_no)
