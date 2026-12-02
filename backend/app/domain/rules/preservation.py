"""Compatibility and risk rules (EXCEL_PRESERVATION.md §4 feature matrix, §7.1 blocked edits).

Pure functions over facts gathered by the Excel adapter. ``BLOCK`` = never written; ``WARN`` =
written only after explicit confirmation; ``INFO`` = shown to the user.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from app.domain.entities.files import Compatibility, FileFormat, RiskFlag, RiskLevel
from app.domain.entities.inspection import SheetInfo
from app.domain.value_objects.cell import CellValue, in_range, in_sqref, parse_range

_WB_FLAGS: tuple[tuple[str, RiskLevel], ...] = (
    ("vba", RiskLevel.INFO),
    ("externalLinks", RiskLevel.INFO),
    ("pivotCaches", RiskLevel.WARN),
    ("workbookProtected", RiskLevel.WARN),
    ("date1904", RiskLevel.INFO),
    ("extensionMismatch", RiskLevel.WARN),
    ("calcChain", RiskLevel.INFO),
)
_SHEET_FLAGS: tuple[tuple[str, RiskLevel], ...] = (
    ("protected", RiskLevel.WARN),
    ("mergeCells", RiskLevel.INFO),
    ("arrayRanges", RiskLevel.INFO),
    ("sharedMasters", RiskLevel.INFO),
    ("tables", RiskLevel.INFO),
    ("dataValidations", RiskLevel.INFO),
    ("richTextCells", RiskLevel.INFO),
    ("longNumbers", RiskLevel.WARN),
    ("drawing", RiskLevel.INFO),
    ("sparklines", RiskLevel.INFO),
)


def _flag_code(key: str) -> str:
    out = "".join("_" + ch if ch.isupper() else ch.upper() for ch in key)
    return out.lstrip("_")


def assess_workbook(
    fmt: FileFormat, workbook: Mapping[str, Any], sheets: Iterable[SheetInfo]
) -> tuple[tuple[RiskFlag, ...], Compatibility]:
    flags: list[RiskFlag] = []
    for key, level in _WB_FLAGS:
        value = workbook.get(key)
        if value:
            params = {"count": value} if isinstance(value, int) and not isinstance(value, bool) else {}
            flags.append(RiskFlag(_flag_code(key), level, f"risk.workbook.{key}", params=params))
    sheet_list = list(sheets)
    editable = 0
    for sh in sheet_list:
        if not sh.editable:
            flags.append(
                RiskFlag(
                    "SHEET_NOT_EDITABLE",
                    RiskLevel.WARN,
                    "risk.sheet.notEditable",
                    sheet=sh.name,
                    params={"reason": sh.not_editable_reason or "unknown"},
                )
            )
            continue
        editable += 1
        for key, level in _SHEET_FLAGS:
            value = sh.features.get(key)
            if value:
                count = len(value) if isinstance(value, list) else value if isinstance(value, int) else 1
                flags.append(
                    RiskFlag(
                        _flag_code(key),
                        level,
                        f"risk.sheet.{key}",
                        sheet=sh.name,
                        params={"count": int(count)},
                    )
                )
    if fmt is FileFormat.XLS or workbook.get("readOnly") or editable == 0:
        compat = Compatibility.READ_ONLY
    elif any(f.level is RiskLevel.WARN for f in flags):
        compat = Compatibility.LIMITED
    else:
        compat = Compatibility.FULL
    return tuple(flags), compat


def overall_level(flags: Iterable[RiskFlag], compatibility: Compatibility) -> str:
    """API ``RiskAssessment.overall``: OK | WARN | READ_ONLY | BLOCKED."""
    if compatibility is Compatibility.BLOCKED:
        return "BLOCKED"
    if compatibility is Compatibility.READ_ONLY:
        return "READ_ONLY"
    return "WARN" if any(f.level is not RiskLevel.INFO for f in flags) else "OK"


ALLOWED_NEW_TYPES = frozenset({"z", "s", "n", "b", "d", "f"})


def assess_cell_edit(
    fmt: FileFormat,
    sheet: SheetInfo,
    row: int,
    col: int,
    old: CellValue | None,
    new: CellValue,
    date_styles: frozenset[int],
) -> list[RiskFlag]:
    """Risks of writing ``new`` into an existing cell position (no structural change, ADR-036)."""
    flags: list[RiskFlag] = []

    def block(code: str, key: str) -> None:
        flags.append(RiskFlag(code, RiskLevel.BLOCK, f"risk.edit.{key}", sheet=sheet.name))

    def warn(code: str, key: str) -> None:
        flags.append(RiskFlag(code, RiskLevel.WARN, f"risk.edit.{key}", sheet=sheet.name))

    if fmt is FileFormat.XLS:
        block("READ_ONLY_FORMAT", "readOnlyFormat")
        return flags
    if not sheet.editable:
        block("SHEET_NOT_EDITABLE", "sheetNotEditable")
        return flags
    if new.t not in ALLOWED_NEW_TYPES:
        block("UNSUPPORTED_VALUE_TYPE", "unsupportedValueType")
    if fmt is FileFormat.CSV:
        if new.t not in ("s", "z"):
            block("CSV_TEXT_ONLY", "csvTextOnly")
        return flags
    f = sheet.features
    for ref in f.get("mergeCells", []):
        try:
            r1, c1, _r2, _c2 = parse_range(ref)
        except ValueError:
            continue
        if in_range(ref, row, col) and (row, col) != (r1, c1):
            block("MERGED_CELL", "mergedCell")
            break
    if any(in_range(ref, row, col) for ref in f.get("arrayRanges", [])):
        block("ARRAY_FORMULA", "arrayFormula")
    if any(in_range(ref, row, col) for ref in f.get("sharedMasters", [])):
        block("SHARED_FORMULA_MASTER", "sharedFormulaMaster")
    elif any(in_range(ref, row, col) for ref in f.get("sharedRanges", [])):
        # a dependent: the writer replaces it by a standalone cell (unshared); the master and the
        # other dependents keep their bytes (EXCEL_PRESERVATION.md §4)
        warn("SHARED_FORMULA_DEPENDENT", "sharedFormulaDependent")
    for table in f.get("tables", []):
        header_rows = int(table.get("headerRowCount", 1))
        if header_rows <= 0:
            continue
        try:
            r1, c1, _r2, c2 = parse_range(str(table.get("ref", "")))
        except ValueError:
            continue
        if r1 <= row < r1 + header_rows and c1 <= col <= c2:
            block("TABLE_HEADER", "tableHeader")
            break
    if f.get("protected"):
        warn("PROTECTED_SHEET", "protectedSheet")
    if old is not None and old.rich:
        warn("RICH_TEXT_LOST", "richTextLost")
    if any(in_sqref(sq, row, col) for sq in f.get("dataValidations", [])):
        warn("DATA_VALIDATION_UNCHECKED", "dataValidationUnchecked")
    if old is not None and old.t == "f" and new.t != "f":
        warn("FORMULA_OVERWRITTEN", "formulaOverwritten")
    if new.t == "f":
        warn("FORMULA_EDIT", "formulaEdit")
    style = old.style if old is not None else None
    if new.t == "d" and (style is None or style not in date_styles):
        warn("DATE_WITHOUT_DATE_STYLE", "dateWithoutDateStyle")
    return flags
