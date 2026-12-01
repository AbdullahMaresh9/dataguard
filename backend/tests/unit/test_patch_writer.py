"""Patch writer details that make undo-after-save byte-exact (EXCEL_PRESERVATION.md §5)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from app.domain.errors import PreservationRiskBlockedError
from app.domain.value_objects.cell import CellValue
from app.infrastructure.excel.patch_writer import CellPatch, SheetPatchSpec, WorkbookContext, write_patched
from tests.fixtures import factory

SHEET = "xl/worksheets/sheet1.xml"
CTX = WorkbookContext("xl/workbook.xml", False, True, "xl/calcChain.xml")


def _sheet_after(tmp_path: Path, *cells: CellPatch) -> bytes:
    tmp_path.mkdir(parents=True, exist_ok=True)
    base = factory.handmade(tmp_path / "base.xlsx")
    out = tmp_path / "out.xlsx.tmp"
    write_patched(base, out, CTX, [SheetPatchSpec(SHEET, list(cells))])
    with zipfile.ZipFile(out) as zf:
        return zf.read(SHEET)


def test_text_already_in_shared_table_is_written_as_reference(tmp_path: Path) -> None:
    xml = _sheet_after(
        tmp_path, CellPatch(3, 1, CellValue("s", "Total")), CellPatch(4, 3, CellValue("s", "New"))
    )
    assert b'<c r="A3" t="s"><v>3</v></c>' in xml  # index of the plain <si>Total</si>
    assert b'<c r="C4" t="inlineStr"><is><t>New</t></is></c>' in xml


def test_rich_shared_string_is_never_reused(tmp_path: Path) -> None:
    xml = _sheet_after(tmp_path, CellPatch(3, 1, CellValue("s", "Rich text")))
    assert b'<c r="A3" t="inlineStr"><is><t>Rich text</t></is></c>' in xml


def test_clearing_an_unstyled_cell_removes_it(tmp_path: Path) -> None:
    xml = _sheet_after(tmp_path, CellPatch(1, 3, CellValue("z", "")))
    assert b'r="C1"' not in xml
    assert b'<c r="B1" t="s"><v>1</v></c><c r="D1" t="s"><v>3</v></c>' in xml


def test_clearing_a_styled_cell_keeps_the_style(tmp_path: Path) -> None:
    xml = _sheet_after(tmp_path, CellPatch(2, 2, CellValue("z", "")))
    assert b'<c r="B2" s="1"/>' in xml


def test_clearing_a_missing_cell_adds_nothing(tmp_path: Path) -> None:
    base = factory.handmade(tmp_path / "base.xlsx")
    with zipfile.ZipFile(base) as zf:
        original = zf.read(SHEET)
    out = tmp_path / "out.xlsx.tmp"
    report = write_patched(
        base,
        out,
        CTX,
        [SheetPatchSpec(SHEET, [CellPatch(5, 1, CellValue("z", "")), CellPatch(3, 3, CellValue("z", ""))])],
    )
    with zipfile.ZipFile(out) as zf:
        assert zf.read(SHEET) == original  # no empty <row r="5"> and no <c r="C3"/>
    assert report.changed_parts == []


def test_removing_the_last_cell_leaves_a_valid_empty_row(tmp_path: Path) -> None:
    xml = _sheet_after(
        tmp_path,
        CellPatch(4, 1, CellValue("z", "")),
        CellPatch(4, 4, CellValue("z", "")),
        CellPatch(4, 2, CellValue("z", "")),
    )
    # B4 is styled (kept); A4 and D4 (unstyled) disappear.
    assert b'<row r="4" spans="1:4" x14ac:dyDescent="0.25"><c r="B4" s="1"/></row>' in xml


def test_error_values(tmp_path: Path) -> None:
    xml = _sheet_after(tmp_path, CellPatch(3, 3, CellValue("e", "#DIV/0!")))
    assert b'<c r="C3" t="e"><v>#DIV/0!</v></c>' in xml
    with pytest.raises(PreservationRiskBlockedError) as exc:
        _sheet_after(tmp_path / "b", CellPatch(3, 3, CellValue("e", "#BOGUS")))
    assert exc.value.params["reason"] == "invalid_error_value"


def test_date_keeps_its_exact_serial(tmp_path: Path) -> None:
    xml = _sheet_after(tmp_path, CellPatch(2, 3, CellValue("d", "2023-03-15T12:00:00", serial="45000.5")))
    assert b'<c r="C2" s="2"><v>45000.5</v></c>' in xml
    xml = _sheet_after(tmp_path / "b", CellPatch(2, 3, CellValue("d", "2023-03-15")))
    assert b'<c r="C2" s="2"><v>45000</v></c>' in xml
