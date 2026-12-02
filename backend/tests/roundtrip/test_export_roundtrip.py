"""Golden round trip through the export (TESTING_STRATEGY.md §4.2, §5 A/H): import → edit → save →
export (download) → re-import the exported file.

* the export is byte-identical to the saved version, and its fresh manifest equals the version's;
* every cell read back from the exported file equals the workspace reading, except the edited cell;
* the vault original is untouched (TEST A covers the export step too).

Fixtures: every generated fixture that can be edited, plus any workbook saved by Microsoft Excel
placed in ``tests/fixtures/golden_excel/`` (picked up automatically; the folder is provided by the
project owner — TESTING_STRATEGY §4.2). Legacy XLS goes through the values-only conversion.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.infrastructure.excel.engine import ExcelEngine, NullSink
from app.infrastructure.excel.export_writer import manifest_diff
from tests.fixtures import factory
from tests.roundtrip.test_import_edit_save_roundtrip import pick_target, read_all
from tests.support import API, cell_set, create_ws, import_file, save, sha256, wait_job, ws_root

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "golden_excel"
GENERATED = [
    "normal_students.xlsx",
    "dirty_quality.xlsx",
    "formulas.xlsx",
    "merged_hidden.xlsx",
    "tables_filters.xlsx",
    "unsupported_features.xlsx",
    "long_numbers.xlsx",
    "dates_mixed.xlsx",
    "excel_like.xlsx",
    "matching_pair.xlsx",
    "csv_utf8.csv",
    "csv_utf8_bom.csv",
    "csv_utf16le.csv",
    "csv_cp1256.csv",
    "csv_semicolon_lf.csv",
]
GOLDEN = sorted(
    p.name for p in GOLDEN_DIR.glob("*") if p.suffix.lower() in (".xlsx", ".xlsm", ".csv", ".xls")
)


def build(name: str, tmp_path: Path) -> Path:
    if name in GOLDEN:
        target = tmp_path / name
        target.write_bytes((GOLDEN_DIR / name).read_bytes())
        return target
    if name == "macro.xlsm":
        return factory.with_vba_signature(
            factory.macro_xlsm(tmp_path / "plain.xlsm", tmp_path), tmp_path / name
        )
    return factory.BUILDERS[name](tmp_path / name)


def export_download(client: TestClient, file_id: str, fmt: str) -> tuple[dict[str, Any], bytes]:
    r = client.post(f"{API}/exports", json={"fileId": file_id, "format": fmt, "target": {"mode": "download"}})
    assert r.status_code == 202, r.text
    wait_job(client, r.json()["jobId"])
    exp = client.get(f"{API}/exports/{r.json()['exportId']}").json()
    assert exp["status"] == "completed", exp
    data = client.get(f"{API}/exports/{exp['id']}/download")
    assert data.status_code == 200
    return exp, data.content


@pytest.mark.parametrize("name", [*GENERATED, "macro.xlsm", *[f"golden:{n}" for n in GOLDEN]])
def test_export_round_trip(name: str, client: TestClient, settings: Settings, tmp_path: Path) -> None:
    name = name.removeprefix("golden:")
    src = build(name, tmp_path)
    src_sha = sha256(src)
    ext = src.suffix.lower().lstrip(".")
    ws_id = create_ws(client)
    original = import_file(client, ws_id, src)
    if original["format"] == "xls":
        pytest.skip("legacy XLS: covered by test_xls_round_trip_through_conversion")
    sheet, row, col, uid = pick_target(client, ws_id, original["id"])
    new_value = {"t": "s", "raw": "قيمة مصدّرة \u2014 Exported"}
    r = cell_set(client, ws_id, [(uid, col, new_value)])
    if r.status_code == 409:
        codes = sorted({x["code"] for x in r.json()["params"]["risks"]})
        r = cell_set(client, ws_id, [(uid, col, new_value)], ack=codes)
    assert r.status_code == 200, r.text
    assert save(client, original["id"])["status"] == "succeeded"
    before = read_all(client, original["id"])  # the workspace view after the save
    saved = client.get(f"{API}/files/{original['id']}").json()
    exp, data = export_download(client, original["id"], original["format"])
    assert exp["sha256"] == saved["currentVersion"]["sha256"]

    (tmp_path / "rt").mkdir()
    copy = tmp_path / "rt" / src.name  # same name: CSV sheet names derive from the file name
    copy.write_bytes(data)
    if ext in ("xlsx", "xlsm"):
        engine = ExcelEngine()
        fresh = engine.inspect(copy, engine.probe(copy, ext), NullSink(), sheet_name="x").manifest
        root = ws_root(settings.data_dir, ws_id)
        version_manifest = engine.inspect(
            root / "versions" / original["id"] / f"v0002.{ext}",
            engine.probe(copy, ext),
            NullSink(),
            sheet_name="x",
        ).manifest
        assert manifest_diff(version_manifest, fresh) == []
    reimported = import_file(client, create_ws(client, "RT"), copy)
    after = read_all(client, reimported["id"])
    assert after.keys() == before.keys()
    for sheet_name, rows_before in before.items():
        assert after[sheet_name].keys() == rows_before.keys(), sheet_name
        for r_no, cells in rows_before.items():
            got = after[sheet_name][r_no]
            assert [_plain(c) for c in got] == [_plain(c) for c in cells], (sheet_name, r_no)
    edited = after[sheet["name"]][row][col - 1]
    assert edited is not None and (edited["t"], edited["raw"]) == ("s", new_value["raw"])
    # TEST A: the uploaded original and its vault copy never change, the export included
    assert sha256(src) == src_sha
    vault = list((ws_root(settings.data_dir, ws_id) / "vault" / "originals").iterdir())
    assert [sha256(p) for p in vault] == [src_sha]


def _plain(cell: Any) -> Any:
    """A cell as read back; ``stale`` depends on the file's edit history, not on its content."""
    if cell is None:
        return None
    return {k: v for k, v in cell.items() if k != "stale"}


def test_xls_round_trip_through_conversion(client: TestClient, tmp_path: Path) -> None:
    from tests.fixtures.xls_builder import legacy_students

    src = legacy_students(tmp_path / "legacy.xls")
    ws_id = create_ws(client)
    original = import_file(client, ws_id, src)
    before = read_all(client, original["id"])
    exp, data = export_download(client, original["id"], "xlsx")
    assert exp["exportType"] == "xls_converted"
    copy = tmp_path / "legacy.xlsx"
    copy.write_bytes(data)
    reimported = import_file(client, create_ws(client, "RT"), copy)
    after = read_all(client, reimported["id"])
    assert after.keys() == before.keys()
    for sheet_name, rows_before in before.items():
        for r_no, cells in rows_before.items():
            got = after[sheet_name][r_no]
            # values only: XLS styles are not carried over (dates get a plain date format)
            assert [(c or {}).get("raw") for c in got] == [(c or {}).get("raw") for c in cells], (
                sheet_name,
                r_no,
            )
            assert [(c or {}).get("t") for c in got] == [(c or {}).get("t") for c in cells], (
                sheet_name,
                r_no,
            )
