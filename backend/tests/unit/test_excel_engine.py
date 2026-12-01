"""Excel adapter units: container safety, dates, surgical writer + verifier (incl. negative cases), CSV."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from app.domain.entities.files import FileFormat
from app.domain.entities.inspection import SavePlan, SheetSavePlan
from app.domain.errors import (
    PreservationRiskBlockedError,
    UnsafeArchiveError,
    VerificationFailedError,
)
from app.domain.rules.excel_dates import iso_to_serial, serial_to_iso
from app.domain.value_objects.cell import CellValue
from app.infrastructure.excel import csv_io
from app.infrastructure.excel.container import SafetyLimits, probe
from app.infrastructure.excel.engine import ExcelEngine, NullSink
from app.infrastructure.excel.patch_writer import CellPatch, SheetPatchSpec, WorkbookContext, write_patched
from app.infrastructure.excel.verifier import ExpectedCell, verify_ooxml
from tests.fixtures import factory

SHEET = "xl/worksheets/sheet1.xml"


def rewrite(src: Path, dst: Path, change: dict[str, bytes | None]) -> Path:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            if info.filename in change:
                data = change[info.filename]
                if data is not None:
                    zout.writestr(info, data)
            else:
                zout.writestr(info, zin.read(info.filename))
    return dst


# ------------------------------------------------------------------ dates
@pytest.mark.parametrize(
    ("iso", "serial", "d1904"),
    [
        ("1900-01-01", "1", False),
        ("1900-02-28", "59", False),
        ("1900-02-29", "60", False),  # Excel's fictitious leap day
        ("1900-03-01", "61", False),
        ("2023-03-15", "45000", False),
        ("2023-03-15T12:00:00", "45000.5", False),
        ("1904-01-02", "1", True),
        ("2024-03-01", "43890", True),
    ],
)
def test_dates_round_trip(iso: str, serial: str, d1904: bool) -> None:
    assert iso_to_serial(iso, d1904) == serial
    assert serial_to_iso(serial, d1904) == iso


@pytest.mark.parametrize("bad", ["2023-13-01", "15/03/2023", "", "10000-01-01", "24:00"])
def test_invalid_dates_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        iso_to_serial(bad, False)


# ------------------------------------------------------------------ container
def test_too_many_parts_and_total_size_limits(tmp_path: Path) -> None:
    path = factory.handmade(tmp_path / "h.xlsx")
    with pytest.raises(UnsafeArchiveError) as exc:
        probe(path, "xlsx", SafetyLimits(max_parts=3))
    assert exc.value.params["reason"] == "part_count"
    with pytest.raises(UnsafeArchiveError) as exc:
        probe(path, "xlsx", SafetyLimits(max_total_uncompressed=1000))
    assert exc.value.params["reason"] == "total_size"


def test_extension_mismatch_is_only_a_warning(tmp_path: Path) -> None:
    path = factory.formulas(tmp_path / "f.xlsx")
    result = probe(path, "xlsm")
    assert result.format is FileFormat.XLSX and result.warnings == ("EXTENSION_MISMATCH",)


def test_duplicate_part_names_rejected(tmp_path: Path) -> None:
    path = factory.handmade(tmp_path / "h.xlsx")
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("XL/Workbook.xml", "<x/>")  # same name, different case
    with pytest.raises(UnsafeArchiveError) as exc:
        probe(path, "xlsx")
    assert exc.value.params["reason"] == "duplicate_part"


# ------------------------------------------------------------------ writer + verifier
def _patch(tmp_path: Path, cells: list[CellPatch]) -> tuple[Path, Path, object]:
    base = factory.handmade(tmp_path / "base.xlsx")
    out = tmp_path / "out.xlsx.tmp"
    ctx = WorkbookContext("xl/workbook.xml", False, True, "xl/calcChain.xml")
    report = write_patched(base, out, ctx, [SheetPatchSpec(SHEET, cells)])
    return base, out, report


def test_verifier_accepts_the_writer_output(tmp_path: Path) -> None:
    cells = [
        CellPatch(3, 1, CellValue("s", "نص & <وسم>")),
        CellPatch(4, 2, CellValue("n", "12345678901234567")),
    ]
    base, out, report = _patch(tmp_path, cells)
    expected = [ExpectedCell(SHEET, c.row, c.col, c.value) for c in cells]
    result = verify_ooxml(base, out, "xl/workbook.xml", expected, report, {})  # type: ignore[arg-type]
    assert result["passed"] and result["cellsVerified"] == 2
    assert {"row_fingerprints", "target_cells", "independent_reopen"} <= set(result["checks"])


@pytest.mark.parametrize(
    ("tamper", "check"),
    [
        ("other_row", "row_fingerprint"),
        ("same_row_other_cell", "non_target_cell"),
        ("styles", "unexpected_part_change"),
        ("drop_part", "part_list"),
        ("wrong_value", "target_value"),
    ],
)
def test_verifier_detects_unexpected_changes(tmp_path: Path, tamper: str, check: str) -> None:
    cells = [CellPatch(3, 1, CellValue("s", "new"))]
    base, out, report = _patch(tmp_path, cells)
    expected = [ExpectedCell(SHEET, 3, 1, CellValue("s", "new"))]
    with zipfile.ZipFile(out) as zf:
        sheet = zf.read(SHEET)
        styles = zf.read("xl/styles.xml")
    if tamper == "other_row":  # B4 lives in a row that was not edited
        target = rewrite(out, tmp_path / "t.xlsx", {SHEET: sheet.replace(b"<v>30</v>", b"<v>31</v>", 1)})
    elif tamper == "same_row_other_cell":  # B3 shares the row with the edited A3
        target = rewrite(out, tmp_path / "t.xlsx", {SHEET: sheet.replace(b"<v>20</v>", b"<v>21</v>", 1)})
    elif tamper == "styles":
        target = rewrite(out, tmp_path / "t.xlsx", {"xl/styles.xml": styles.replace(b"#,##0.00", b"#,##0.0")})
    elif tamper == "drop_part":
        target = rewrite(out, tmp_path / "t.xlsx", {"xl/sharedStrings.xml": None})
    else:
        target = out
        expected = [ExpectedCell(SHEET, 3, 1, CellValue("s", "something else"))]
    with pytest.raises(VerificationFailedError) as exc:
        verify_ooxml(base, target, "xl/workbook.xml", expected, report, {})  # type: ignore[arg-type]
    assert exc.value.params["check"] == check


@pytest.mark.parametrize(
    ("row", "col", "value", "reason"),
    [
        (2, 2, CellValue("n", "1,5"), "invalid_number"),
        (2, 2, CellValue("b", "yes"), "invalid_boolean"),
        (2, 3, CellValue("d", "soon"), "invalid_date"),
        (2, 1, CellValue("f", "", formula=""), "empty_formula"),
    ],
)
def test_writer_refuses_malformed_values(
    tmp_path: Path, row: int, col: int, value: CellValue, reason: str
) -> None:
    with pytest.raises(PreservationRiskBlockedError) as exc:
        _patch(tmp_path, [CellPatch(row, col, value)])
    assert exc.value.params["reason"] == reason
    assert not (tmp_path / "out.xlsx.tmp").exists()  # nothing half-written is left


def test_writer_refuses_shared_formula_master(tmp_path: Path) -> None:
    with pytest.raises(PreservationRiskBlockedError):
        _patch(tmp_path, [CellPatch(2, 4, CellValue("n", "1"))])  # D2 = master of the shared formula


def test_engine_write_verified_for_xlsm_keeps_vba_bytes(tmp_path: Path) -> None:
    base = factory.macro_xlsm(tmp_path / "m.xlsm", tmp_path)
    engine = ExcelEngine()
    probe_ = engine.probe(base, "xlsm")
    insp = engine.inspect(base, probe_, NullSink(), sheet_name="x")
    plan = SavePlan(
        format=FileFormat.XLSM,
        main_part=insp.summary["mainPart"],
        date1904=False,
        has_formulas=insp.summary["formulaCount"] > 0,
        calc_chain_part=insp.summary["calcChainPart"],
        csv_dialect=None,
        sheets=(SheetSavePlan(0, insp.sheets[0].part, {}, ((2, 1, CellValue("s", "macro-safe")),)),),
    )
    staged = tmp_path / "next.xlsm.tmp"
    artifact = engine.write_verified(base, staged, plan)
    assert artifact.verification["passed"]
    with zipfile.ZipFile(base) as a, zipfile.ZipFile(staged) as b:
        assert a.read("xl/vbaProject.bin") == b.read("xl/vbaProject.bin")
        assert a.read("[Content_Types].xml") == b.read("[Content_Types].xml")


# ------------------------------------------------------------------ CSV
def test_csv_sniff_and_patch_round_trip() -> None:
    raw = b'id;name;note\r\n001;"Ali; Jr";"multi\r\nline"\r\n002;Sara;\r\n'
    text, dialect = csv_io.sniff(raw)
    assert dialect.delimiter == ";" and dialect.line_ending == "\r\n" and dialect.roundtrip
    records = list(csv_io.parse(text, ";"))
    assert [r.fields for r in records] == [
        ["id", "name", "note"],
        ["001", "Ali; Jr", "multi\r\nline"],
        ["002", "Sara", ""],
    ]
    patched = csv_io.patch_text(text, dialect, {3: {2: 'S "quoted"'}})
    assert patched.startswith(text[: records[2].start])
    assert patched.endswith("\r\n")
    again = list(csv_io.parse(patched, ";"))
    assert again[2].fields == ["002", 'S "quoted"', ""] and again[1].fields == records[1].fields


def test_csv_unencodable_value_refused(tmp_path: Path) -> None:
    src = factory.csv_file(tmp_path / "a.csv", encoding="cp1256", bom=False, delimiter=",", newline="\r\n")
    _text, dialect = csv_io.sniff(src.read_bytes())
    with pytest.raises(PreservationRiskBlockedError):
        csv_io.write_patched_csv(src, tmp_path / "b.csv.tmp", dialect, {2: {2: "emoji 😀"}})
    assert not (tmp_path / "b.csv.tmp").exists()


# ---------------------------------------------------------------- scanner: light mode == decoded mode
_TRICKY_SHEET = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    b'<dimension ref="A1:D4"/><sheetData>'
    b'<row r="1" spans="1:4"><c r="A1" t="inlineStr"><is><r><t>a</t></r><r><t>b</t></r></is></c>'
    b'<c r="B1" t="inlineStr"><is><t>plain</t></is></c><c r="D1"><v>1234567890123456789</v></c></row>'
    b'<row r="2"><c r="A2"><f t="shared" ref="A2:A3" si="0">B2*2</f><v>4</v></c>'
    b'<c r="B2"><f t="array" ref="B2:B3">C2:C3*2</f><v>1</v></c><c r="C2" t="s"><v>0</v></c></row>'
    b'<row r="3"><c r="A3"><f t="shared" si="0"/><v>4</v></c>'
    b'<c r="C3" t="str"><v>12345678901234567</v></c></row>'
    b"<row><c><v>0.1234567890123456</v></c><c/></row>"
    b'</sheetData><mergeCells count="1"><mergeCell ref="C4:D4"/></mergeCells></worksheet>'
)


def _scan_all(zf: zipfile.ZipFile, part: str, **kw: object) -> tuple[object, list[str]]:
    from app.infrastructure.excel.sheet_reader import SheetScanner

    scanner = SheetScanner(zf, part, **kw)  # type: ignore[arg-type]
    fps = [row.fingerprint for row in scanner.rows()]
    return scanner.summary, fps


@pytest.mark.parametrize("name", ["tricky", *[n for n in factory.BUILDERS if n.endswith(".xlsx")]])
def test_light_scan_summary_equals_decoded_scan(name: str, tmp_path: Path) -> None:
    if name == "tricky":
        path = tmp_path / "tricky.xlsx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr(SHEET, _TRICKY_SHEET)
    else:
        path = factory.BUILDERS[name](tmp_path / name)
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        pytest.skip("not a zip")
    with zf:
        parts = [n for n in zf.namelist() if n.startswith("xl/worksheets/") and n.endswith(".xml")]
        for part in parts:
            if name.startswith(("corrupt_", "malicious_")):
                continue  # hostile parts are covered by the probe/scanner rejection tests
            full, fp_full = _scan_all(zf, part)
            light, fp_light = _scan_all(zf, part, decode_rows=frozenset())
            assert light == full
            assert fp_light == fp_full
            if name == "tricky":
                s = full
                assert (s.rich_text_cells, s.long_numbers, s.formula_count) == (1, 2, 3)  # type: ignore[attr-defined]
                assert s.shared_masters == ["A2"] and s.array_ranges == ["B2:B3"]  # type: ignore[attr-defined]
                assert s.implicit_refs and s.max_row == 4 and s.max_col == 4  # type: ignore[attr-defined]
