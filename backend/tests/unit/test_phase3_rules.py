"""Domain rules added in Phase 3: header detection, new-value validation, edit risks, search text."""

from __future__ import annotations

import pytest

from app.application.use_cases.files import clean_filename
from app.domain.entities.files import FileFormat, RiskLevel
from app.domain.entities.inspection import SheetInfo
from app.domain.errors import ValidationFailedError
from app.domain.rules.cell_edit import normalize_new_value
from app.domain.rules.header import detect_header, infer_column_type
from app.domain.rules.preservation import assess_cell_edit
from app.domain.rules.search import search_text
from app.domain.value_objects.cell import CellValue

S = lambda v: CellValue("s", v)  # noqa: E731
N = lambda v: CellValue("n", v)  # noqa: E731


def test_header_detected_after_title_row() -> None:
    rows = [
        (1, [S("تقرير الطلاب")]),
        (2, [S("الرقم"), S("الاسم"), S("المبلغ")]),
        (3, [S("1001"), S("أحمد"), N("10")]),
        (4, [S("1002"), S("سارة"), N("12")]),
    ]
    assert detect_header(rows) == 2


def test_no_header_when_first_row_is_data() -> None:
    rows = [(1, [N("1"), N("2")]), (2, [N("3"), N("4")])]
    assert detect_header(rows) is None


def test_header_with_duplicate_titles_is_not_a_header() -> None:
    rows = [(1, [S("x"), S("x")]), (2, [N("1"), N("2")])]
    assert detect_header(rows) is None


@pytest.mark.parametrize(
    ("values", "kind"),
    [
        ([N("1"), N("2.5")], "number"),
        ([S("0771234567"), S("0772345678")], "identifier"),
        ([S("+964 771 234 5678")], "phone"),
        ([S("a@b.iq")], "email"),
        ([S("أحمد"), S("سارة")], "text"),
        ([None, CellValue("z")], "empty"),
    ],
)
def test_column_type_inference(values: list[CellValue | None], kind: str) -> None:
    assert infer_column_type(values) == kind


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (CellValue("s", " نص "), CellValue("s", " نص ")),  # text kept verbatim, spaces included
        (CellValue("n", " 12.50 "), CellValue("n", "12.50")),
        (CellValue("b", "true"), CellValue("b", "1")),
        (CellValue("d", "2024-02-29"), CellValue("d", "2024-02-29", serial="45351")),
        (CellValue("f", "", formula="=SUM(A1:A3)"), CellValue("f", "", formula="SUM(A1:A3)", kind="normal")),
        (CellValue("s", "x", style=7), CellValue("s", "x")),  # the client cannot choose a style
    ],
)
def test_new_value_normalised(value: CellValue, expected: CellValue) -> None:
    assert normalize_new_value(value, date1904=False) == expected


@pytest.mark.parametrize(
    "value",
    [
        CellValue("n", "1e999"),
        CellValue("n", "abc"),
        CellValue("b", "2"),
        CellValue("e", "#N/A"),
        CellValue("f", "", formula="="),
        CellValue("s", "x" * 32_768),
    ],
)
def test_invalid_new_values(value: CellValue) -> None:
    with pytest.raises(ValidationFailedError):
        normalize_new_value(value, date1904=False)


def _sheet(**features: object) -> SheetInfo:
    return SheetInfo(index=0, name="S", features=dict(features))


def _codes(flags: list) -> dict[str, RiskLevel]:  # type: ignore[type-arg]
    return {f.code: f.level for f in flags}


def test_edit_risks_block_and_warn() -> None:
    sheet = _sheet(
        mergeCells=["A1:C1"],
        arrayRanges=["E5:F5"],
        sharedMasters=["D2"],
        tables=[{"ref": "A3:C9", "headerRowCount": 1}],
        dataValidations=["B4:B9"],
        protected=True,
    )
    x = S("x")
    assert (
        _codes(assess_cell_edit(FileFormat.XLSX, sheet, 1, 2, None, x, frozenset()))["MERGED_CELL"]
        is RiskLevel.BLOCK
    )
    assert "MERGED_CELL" not in _codes(assess_cell_edit(FileFormat.XLSX, sheet, 1, 1, None, x, frozenset()))
    assert "ARRAY_FORMULA" in _codes(assess_cell_edit(FileFormat.XLSX, sheet, 5, 6, None, x, frozenset()))
    assert "SHARED_FORMULA_MASTER" in _codes(
        assess_cell_edit(FileFormat.XLSX, sheet, 2, 4, None, x, frozenset())
    )
    assert "TABLE_HEADER" in _codes(assess_cell_edit(FileFormat.XLSX, sheet, 3, 2, None, x, frozenset()))
    body = _codes(
        assess_cell_edit(FileFormat.XLSX, sheet, 5, 2, CellValue("s", "r", rich=True), x, frozenset())
    )
    assert body == {
        "PROTECTED_SHEET": RiskLevel.WARN,
        "RICH_TEXT_LOST": RiskLevel.WARN,
        "DATA_VALIDATION_UNCHECKED": RiskLevel.WARN,
    }
    date = CellValue("d", "2024-01-01", serial="45292")
    assert "DATE_WITHOUT_DATE_STYLE" in _codes(
        assess_cell_edit(FileFormat.XLSX, _sheet(), 9, 9, None, date, frozenset())
    )
    styled = CellValue("n", "1", style=4)
    assert assess_cell_edit(FileFormat.XLSX, _sheet(), 9, 9, styled, date, frozenset({4})) == []


def test_csv_and_xls_edit_rules() -> None:
    assert _codes(assess_cell_edit(FileFormat.CSV, _sheet(), 2, 1, None, N("1"), frozenset())) == {
        "CSV_TEXT_ONLY": RiskLevel.BLOCK
    }
    assert assess_cell_edit(FileFormat.CSV, _sheet(), 2, 1, None, S("1"), frozenset()) == []
    assert "READ_ONLY_FORMAT" in _codes(
        assess_cell_edit(FileFormat.XLS, _sheet(), 2, 1, None, S("1"), frozenset())
    )


def test_search_text_normalises_and_uses_cached_formula_values() -> None:
    cells = [S("  \uff21hmed  "), None, CellValue("f", "", formula="A1", cached=N("42")), CellValue("z")]
    assert search_text(cells) == "ahmed 42"


@pytest.mark.parametrize(
    ("raw", "clean"),
    [("C:\\Users\\me\\ملف.xlsx", "ملف.xlsx"), ("../../etc/passwd", "passwd"), ("a\x00b.csv", "ab.csv")],
)
def test_clean_filename(raw: str, clean: str) -> None:
    assert clean_filename(raw) == clean


@pytest.mark.parametrize("raw", ["", "..", "/"])
def test_clean_filename_rejects_empty(raw: str) -> None:
    with pytest.raises(ValidationFailedError):
        clean_filename(raw)
