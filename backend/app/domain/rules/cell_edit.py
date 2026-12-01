"""Validation of a new cell value before it becomes an operation item (API_CONTRACTS.md §3)."""

from __future__ import annotations

import math
import re

from app.domain.errors import ValidationFailedError
from app.domain.rules.excel_dates import iso_to_serial
from app.domain.value_objects.cell import CellValue

MAX_TEXT = 32_767  # Excel's per-cell limit
MAX_FORMULA = 8_192
MAX_COL = 16_384
MAX_ROW = 1_048_576
_NUMBER = re.compile(r"^-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")


def _bad(reason: str) -> ValidationFailedError:
    return ValidationFailedError("invalid cell value", {"field": "newValue", "reason": reason})


def normalize_new_value(value: CellValue, date1904: bool) -> CellValue:
    """Checked copy of ``value`` carrying only what the writer uses (style is never client-set)."""
    if value.t == "z":
        return CellValue("z")
    if value.t == "s":
        if len(value.raw) > MAX_TEXT:
            raise _bad("text_too_long")
        return CellValue("s", value.raw)
    if value.t == "n":
        raw = value.raw.strip()
        if not _NUMBER.match(raw) or not math.isfinite(float(raw)):
            raise _bad("invalid_number")
        return CellValue("n", raw)
    if value.t == "b":
        raw = {"true": "1", "false": "0"}.get(value.raw.strip().lower(), value.raw.strip())
        if raw not in ("0", "1"):
            raise _bad("invalid_boolean")
        return CellValue("b", raw)
    if value.t == "d":
        try:
            serial = iso_to_serial(value.raw, date1904)
        except ValueError as exc:
            raise _bad("invalid_date") from exc
        return CellValue("d", value.raw.strip(), serial=serial)
    if value.t == "f":
        formula = (value.formula or "").strip().removeprefix("=")
        if not formula or len(formula) > MAX_FORMULA:
            raise _bad("invalid_formula")
        return CellValue("f", "", formula=formula, kind="normal")
    raise _bad("unsupported_type")


def restorable_value(old: CellValue | None) -> CellValue | None:
    """The value a compensation (undo/redo after a save) writes to put ``old`` back into the file.

    Values are restored exactly; a string found in the shared-string table is written as a
    reference to it (patch writer), so its bytes come back too. Limits: a formula comes back as a
    normal formula without its cached result (Excel recalculates on load), and rich text comes back
    as plain text. ``None`` when the old value cannot be written (formula text unknown).
    """
    if old is None or old.t == "z":
        return CellValue("z")
    if old.t == "f":
        formula = (old.formula or "").removeprefix("=")
        return CellValue("f", formula=formula, kind="normal") if formula else None
    if old.t == "d":
        return CellValue("d", old.raw, serial=old.serial)
    return CellValue(old.t, old.raw)
