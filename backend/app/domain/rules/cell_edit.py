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
