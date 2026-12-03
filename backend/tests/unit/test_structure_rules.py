"""Pure shifting rules of whole-row/column deletion (Phase 8.1)."""

from __future__ import annotations

import pytest

from app.domain.entities.files import FileFormat, RiskLevel
from app.domain.entities.structure import Axis
from app.domain.rules.structure import (
    StructureBlockedError,
    area_hits,
    assess_structure,
    normalise_indexes,
    restore_index,
    shift_area,
    shift_defined_name,
    shift_formula,
    shift_index,
    shift_span,
    shift_sqref,
)

R, C = Axis.ROW, Axis.COL


def test_shift_and_restore_index_are_inverse() -> None:
    deleted = (3, 4, 9)
    survivors = [i for i in range(1, 15) if i not in deleted]
    moved = [shift_index(i, deleted) for i in survivors]
    assert moved == list(range(1, len(survivors) + 1))
    assert [restore_index(m, deleted) for m in moved if m is not None] == survivors
    assert shift_index(4, deleted) is None


def test_shift_span() -> None:
    assert shift_span(2, 10, (3, 4)) == (2, 8)
    assert shift_span(3, 4, (3, 4)) is None
    assert shift_span(5, 6, (1,)) == (4, 5)


@pytest.mark.parametrize(
    ("area", "axis", "deleted", "expected"),
    [
        ("A1:C10", R, (2,), "A1:C9"),
        ("$A$5", R, (2, 3), "$A$3"),
        ("B2:D2", R, (2,), None),
        ("A1:G1", C, (3,), "A1:F1"),
        ("C:E", C, (1,), "B:D"),
        ("3:5", R, (4,), "3:4"),
        ("E5", C, (5,), None),
    ],
)
def test_shift_area(area: str, axis: Axis, deleted: tuple[int, ...], expected: str | None) -> None:
    assert shift_area(area, axis, deleted) == expected


def test_shift_sqref_drops_deleted_areas() -> None:
    assert shift_sqref("A2 B4:B6 C9", R, (2, 5)) == "B3:B4 C7"
    assert shift_sqref("A2", R, (2,)) == ""
    assert area_hits("A1:C3", R, (2,)) and not area_hits("A1:C3", R, (7,))


def test_normalise_indexes() -> None:
    assert normalise_indexes([5, 2, 2], R) == (2, 5)
    for bad in ([], [0], [2_000_000]):
        with pytest.raises(ValueError):
            normalise_indexes(bad, R)


def test_defined_names() -> None:
    assert shift_defined_name("'الطلاب'!$A$2:$F$20", "الطلاب", R, (3,)) == "'الطلاب'!$A$2:$F$19"
    assert shift_defined_name("Other!$A$1:$A$9", "Data", R, (3,)) is None  # untouched
    with pytest.raises(StructureBlockedError):
        shift_defined_name("SUM(Data!$A$1:$A$9)", "Data", R, (3,))


@pytest.mark.parametrize(
    ("formula", "sqref", "axis", "deleted", "expected"),
    [
        ("LEN(TRIM(G3))>0", "G3:G200", R, (5,), "LEN(TRIM(G3))>0"),  # anchor survives
        ("LEN(TRIM(G3))>0", "G3:G200", R, (3,), "LEN(TRIM(G3))>0"),  # anchor deleted: next row
        ("LEN(TRIM(G3))>0", "G3:G200", R, (1,), "LEN(TRIM(G2))>0"),
        ("LEN(TRIM(G3))>0", "G3:G200", C, (3,), "LEN(TRIM(F3))>0"),
        ("A5>$B$10", "A3:A10", R, (4,), "A4>$B$9"),
        ('ISNUMBER(SEARCH("A1",C3))', "C3:C9", C, (1,), 'ISNUMBER(SEARCH("A1",B3))'),
        ("LOG10(A3)>1", "A3:A9", R, (1,), "LOG10(A2)>1"),
        ("TRUE", "A3:A9", R, (1,), "TRUE"),
    ],
)
def test_shift_formula(formula: str, sqref: str, axis: Axis, deleted: tuple[int, ...], expected: str) -> None:
    assert shift_formula(formula, sqref, axis, deleted) == expected


@pytest.mark.parametrize(
    "formula", ["Sheet2!A1>0", "MyName>0", "$B$4>0", "COUNTIF(A:A,A3)>1", "Table1[Col]>0"]
)
def test_shift_formula_blocks_what_it_cannot_move(formula: str) -> None:
    with pytest.raises(StructureBlockedError):
        shift_formula(formula, "A3:A9", R, (4,))


def test_assess_structure_flags() -> None:
    flags = assess_structure(
        FileFormat.XLSX,
        "S",
        {"tableRelIds": ["rId1"], "mergeCells": ["A1:C1"], "protected": True},
        {"formulaCount": 3},
        R,
        (1,),
        1,
        4,
    )
    by_code = {f.code: f.level for f in flags}
    assert by_code["STRUCT_FORMULAS"] is RiskLevel.BLOCK and by_code["STRUCT_TABLE"] is RiskLevel.BLOCK
    assert (
        by_code["STRUCT_MERGE_SHRINK"] is RiskLevel.WARN
        and by_code["STRUCT_HEADER_DELETED"] is RiskLevel.WARN
    )
    assert (
        by_code["STRUCT_VALUES_REMOVED"] is RiskLevel.WARN and by_code["STRUCT_PROTECTED"] is RiskLevel.WARN
    )
    assert {f.reason_key for f in flags} >= {"risk.structure.structFormulas"}
    xls = assess_structure(FileFormat.XLS, "S", {}, {}, R, (1,), None, 0)
    assert [f.code for f in xls] == ["STRUCT_XLS"]
