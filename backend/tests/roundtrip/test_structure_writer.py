"""Structural writer (delete whole rows/columns): shifting, blocking, byte preservation (Phase 8.1)."""

from __future__ import annotations

import hashlib
import zipfile
from collections.abc import Callable
from pathlib import Path

import openpyxl
import pytest

from app.domain.entities.structure import Axis, StructureSpec
from app.domain.errors import PreservationRiskBlockedError
from app.infrastructure.excel import csv_io
from app.infrastructure.excel.structure_writer import plan_structure, write_structure
from tests.fixtures import factory


def _spec(path: Path, axis: Axis, deleted: tuple[int, ...]) -> StructureSpec:
    with path.open("rb") as fh:
        name = openpyxl.load_workbook(fh, read_only=True).sheetnames[0]
    return StructureSpec(axis, deleted, name, "xl/worksheets/sheet1.xml", "xl/workbook.xml")


def _open(path: Path) -> openpyxl.worksheet.worksheet.Worksheet:
    with path.open("rb") as fh:
        return openpyxl.load_workbook(fh).worksheets[0]


def _parts(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as z:
        return {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}


def test_row_delete_keeps_other_parts_byte_identical(tmp_path: Path) -> None:
    src = factory.registration_form(tmp_path / "form.xlsx")
    dst = tmp_path / "out.xlsx"
    report, verification = write_structure(src, dst, "xlsx", _spec(src, Axis.ROW, (4, 6)))
    assert report.blockers == [] and verification["rowsVerified"] == 5
    a, b = _parts(src), _parts(dst)
    assert set(a) == set(b)
    # the sheet, and the workbook for the autofilter's hidden _FilterDatabase name
    assert sorted(n for n in a if a[n] != b[n]) == ["xl/workbook.xml", "xl/worksheets/sheet1.xml"]
    with zipfile.ZipFile(dst) as z:
        assert "!$A$2:$G$5</definedName>" in z.read("xl/workbook.xml").decode()
    sh = _open(dst)
    assert [sh.cell(r, 2).value for r in range(3, 6)] == [factory.FORM_ROWS[i][1] for i in (0, 2, 4)]
    assert sh.freeze_panes == "A3" and sh.column_dimensions["B"].width > 20
    cf = next(iter(sh.conditional_formatting))
    assert str(cf.sqref) == "G3:G199" and cf.rules[0].formula == ["LEN(TRIM(G3))>0"]


def test_column_delete_moves_widths_validation_and_formula(tmp_path: Path) -> None:
    src = factory.registration_form(tmp_path / "form.xlsx")
    dst = tmp_path / "out.xlsx"
    write_structure(src, dst, "xlsx", _spec(src, Axis.COL, (1,)))
    sh = _open(dst)
    assert sh["A2"].value == "الاسم الرباعي" and sh.column_dimensions["A"].width > 20
    assert str(sh.data_validations.dataValidation[0].sqref) == "E3:E201"
    cf = next(iter(sh.conditional_formatting))
    assert str(cf.sqref) == "F3:F201" and cf.rules[0].formula == ["LEN(TRIM(F3))>0"]
    assert sh.auto_filter.ref == "A2:F7"


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        (factory.formulas, "formulas"),
        (factory.tables_filters, "table"),
        (factory.unsupported_features, "drawing"),
    ],
)
def test_blocked_files_are_never_written(tmp_path: Path, make: Callable[[Path], Path], reason: str) -> None:
    src = make(tmp_path / "in.xlsx")
    spec = _spec(src, Axis.ROW, (3,))
    assert reason in {b["reason"] for b in plan_structure(src, "xlsx", spec).blockers}
    dst = tmp_path / "out.xlsx"
    with pytest.raises(PreservationRiskBlockedError):
        write_structure(src, dst, "xlsx", spec)
    assert not dst.exists()


def test_merge_shrinks_and_disappears(tmp_path: Path) -> None:
    src = factory.merged_hidden(tmp_path / "m.xlsx")
    dst = tmp_path / "a.xlsx"
    report, _ = write_structure(src, dst, "xlsx", _spec(src, Axis.COL, (2,)))
    assert [str(r) for r in _open(dst).merged_cells.ranges] == ["A1:B1"]
    dst2 = tmp_path / "b.xlsx"
    report, _ = write_structure(src, dst2, "xlsx", _spec(src, Axis.ROW, (1,)))
    assert report.adjustments.get("mergeRemoved") == 1 and not _open(dst2).merged_cells.ranges


def test_csv_rows_and_columns(tmp_path: Path) -> None:
    src = tmp_path / "t.csv"
    src.write_bytes('الرقم,الاسم,المدينة\r\n1,"أحمد, علي",عدن\r\n2,سعيد,لحج\r\n'.encode())
    _t, dialect = csv_io.sniff(src.read_bytes())
    out = tmp_path / "o.csv"
    write_structure(src, out, "csv", StructureSpec(Axis.ROW, (2,), "t", csv_dialect=dialect.to_json()))
    assert out.read_bytes().decode().splitlines() == ["الرقم,الاسم,المدينة", "2,سعيد,لحج"]
    out2 = tmp_path / "o2.csv"
    write_structure(src, out2, "csv", StructureSpec(Axis.COL, (2,), "t", csv_dialect=dialect.to_json()))
    assert out2.read_bytes().decode().splitlines()[1] == "1,عدن"
