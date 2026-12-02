"""Phase 8 pure rules: audit filter bounds, export file names, shared-formula edit risks, manifest diff."""

from __future__ import annotations

import pytest

from app.domain.entities.files import FileFormat
from app.domain.entities.inspection import SheetInfo
from app.domain.errors import ValidationFailedError
from app.domain.rules.audit_filter import build_filter
from app.domain.rules.export_naming import MAX_STEM, export_file_name, safe_stem
from app.domain.rules.preservation import assess_cell_edit
from app.domain.value_objects.cell import CellValue
from app.infrastructure.excel.export_writer import manifest_diff


# ------------------------------------------------------------------ audit filter
def test_empty_filter() -> None:
    f = build_filter(None, None, None, "", None)
    assert f.empty and f.operation_id is None


def test_date_only_to_covers_the_whole_day() -> None:
    f = build_filter("2026-11-01", "2026-11-30", None, None, None)
    assert f.at_from == "2026-11-01T00:00:00.000Z"
    assert f.at_before == "2026-12-01T00:00:00.000Z"  # exclusive: 23:59:59.999 on the 30th is included


def test_instants_are_normalised_to_utc_and_to_is_inclusive() -> None:
    f = build_filter("2026-12-01T03:00:00+03:00", "2026-12-01T10:15:30.250Z", None, None, None)
    assert f.at_from == "2026-12-01T00:00:00.000Z"
    assert f.at_before == "2026-12-01T10:15:30.251Z"
    naive = build_filter("2026-12-01T05:00:00", None, None, None, None)
    assert naive.at_from == "2026-12-01T05:00:00.000Z"  # no offset = UTC


@pytest.mark.parametrize(("frm", "to", "param"), [("yesterday", None, "from"), (None, "2026-13-01", "to")])
def test_bad_dates_name_the_parameter(frm: str | None, to: str | None, param: str) -> None:
    with pytest.raises(ValidationFailedError) as exc:
        build_filter(frm, to, None, None, None)
    assert exc.value.params == {"param": param}


def test_from_must_be_before_to() -> None:
    with pytest.raises(ValidationFailedError) as exc:
        build_filter("2026-12-02", "2026-12-01", None, None, None)
    assert exc.value.params == {"param": "from"}
    build_filter("2026-12-01", "2026-12-01", None, None, None)  # one whole day is fine


@pytest.mark.parametrize("ok", ["export.completed", "export.*", "file", "file.save_failed", "ws*"])
def test_event_type_pattern_accepted(ok: str) -> None:
    assert build_filter(None, None, None, None, ok).event_type == ok


@pytest.mark.parametrize("bad", ["Export.completed", "export.", "export..x", "a%b", "*", "export.*.x", "x y"])
def test_event_type_pattern_rejected(bad: str) -> None:
    with pytest.raises(ValidationFailedError) as exc:
        build_filter(None, None, None, None, bad)
    assert exc.value.params == {"param": "eventType"}


# ------------------------------------------------------------------ export names
@pytest.mark.parametrize(
    ("requested", "display", "version", "fmt", "expected"),
    [
        (None, "students.xlsx", 3, "xlsx", "students-corrected-v3.xlsx"),
        (None, "كشف الطلاب.xlsm", 1, "xlsm", "كشف الطلاب-corrected-v1.xlsm"),
        (None, "legacy.xls", 1, "xlsx", "legacy-corrected-v1.xlsx"),
        ("  ", "a.csv", 2, "csv", "a-corrected-v2.csv"),
        ("final.xlsx", "a.xlsm", 2, "xlsm", "final.xlsm"),  # the format decides the extension
        ("../../evil", "a.xlsx", 1, "xlsx", "_.._evil.xlsx"),
        ('a<b>c:"d|e?f*', "a.xlsx", 1, "xlsx", "a_b_c__d_e_f_.xlsx"),
        ("CON", "a.xlsx", 1, "xlsx", "_CON.xlsx"),
        ("nul.backup", "a.xlsx", 1, "xlsx", "_nul.backup.xlsx"),
        ("report. . ", "a.xlsx", 1, "xlsx", "report.xlsx"),
        (".hidden", "a.xlsx", 1, "xlsx", "hidden.xlsx"),
        ("\u202ereversed\u200f", "a.xlsx", 1, "xlsx", "reversed.xlsx"),  # bidi controls dropped
        ("...", "a.xlsx", 1, "xlsx", "export.xlsx"),
    ],
)
def test_export_file_name(requested: str | None, display: str, version: int, fmt: str, expected: str) -> None:
    assert export_file_name(requested, display, version, fmt) == expected


def test_long_names_are_capped() -> None:
    assert len(safe_stem("ب" * 500)) == MAX_STEM
    assert safe_stem("e\u0301") == "\u00e9"  # NFC


# ------------------------------------------------------------------ shared formulas (EXCEL_PRESERVATION §4)
SHEET = SheetInfo(
    index=0,
    name="Excel",
    features={"sharedMasters": ["D2"], "sharedRanges": ["D2:D4"], "arrayRanges": ["F2:G3"]},
)
FORMULA = CellValue(t="f", raw="", formula="B2*2")


def _codes(row: int, col: int, new: CellValue) -> list[tuple[str, str]]:
    flags = assess_cell_edit(FileFormat.XLSX, SHEET, row, col, FORMULA, new, frozenset())
    return [(f.code, f.level.name) for f in flags]


def test_shared_master_blocked_dependent_warned_array_blocked() -> None:
    value = CellValue(t="n", raw="1")
    assert ("SHARED_FORMULA_MASTER", "BLOCK") in _codes(2, 4, value)
    assert ("SHARED_FORMULA_DEPENDENT", "WARN") not in _codes(2, 4, value)
    for row in (3, 4):
        assert ("SHARED_FORMULA_DEPENDENT", "WARN") in _codes(row, 4, value)
        assert ("FORMULA_OVERWRITTEN", "WARN") in _codes(row, 4, value)
    assert ("SHARED_FORMULA_DEPENDENT", "WARN") not in _codes(5, 4, value)
    assert ("ARRAY_FORMULA", "BLOCK") in _codes(3, 7, value)


def test_manifests_stored_before_shared_ranges_existed_still_compare() -> None:
    old = {"sheets": [{"features": {"sharedMasters": ["D2"]}}]}
    new = {"sheets": [{"features": {"sharedMasters": ["D2"], "sharedRanges": ["D2:D4"]}}]}
    assert manifest_diff(old, new) == []
    assert manifest_diff(new, old) == ["/sheets[0]/features/sharedRanges"]  # never silently lost
    assert manifest_diff(old, {"sheets": [{"features": {}}]}) == ["/sheets[0]/features/sharedMasters"]
    assert manifest_diff({"a": [1, 2]}, {"a": [1]}) == ["/a[len]"]
