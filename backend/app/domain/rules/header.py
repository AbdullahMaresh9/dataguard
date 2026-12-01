"""Header-row and column-type detection (FR-02, EXCEL_PRESERVATION.md §3 step S7).

The result is a suggestion; the user confirms or changes it (``PUT /worksheets/{id}/header``).
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.domain.value_objects.cell import CellValue

SAMPLE_ROWS = 30
Row = tuple[int, Sequence[CellValue | None]]

_PHONE = re.compile(r"^\+?[\d\s\-()]{7,20}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DIGITS = re.compile(r"^\d+$")


def _non_empty(cells: Sequence[CellValue | None]) -> list[CellValue]:
    return [c for c in cells if c is not None and not c.is_empty and (c.t != "s" or c.raw.strip())]


def detect_header(rows: Sequence[Row]) -> int | None:
    """Row number of the most plausible header among the first rows, or None.

    A header row is mostly text, its values are distinct, it is about as wide as the data below it
    and it is followed by at least one non-empty row.
    """
    sample = [(r, cells) for r, cells in rows[:SAMPLE_ROWS] if _non_empty(cells)]
    if not sample:
        return None
    widest = max(len(_non_empty(c)) for _r, c in sample)
    for i, (r, cells) in enumerate(sample):
        values = _non_empty(cells)
        if len(values) < max(1, (widest + 1) // 2):
            continue
        texts = [c.raw.strip() for c in values if c.t == "s"]
        if len(texts) < 0.8 * len(values):
            continue
        if len(set(texts)) != len(texts):
            continue
        if i + 1 >= len(sample):
            return r if len(sample) == 1 else None
        return r
    return None


def infer_column_type(values: Sequence[CellValue | None]) -> str:
    kinds: set[str] = set()
    for v in values:
        if v is None or v.is_empty:
            continue
        base = v.cached if v.t == "f" and v.cached is not None else v
        if base.t == "n":
            kinds.add("number")
        elif base.t == "d":
            kinds.add("date")
        elif base.t == "b":
            kinds.add("bool")
        elif base.t == "s":
            text = base.raw.strip()
            if not text:
                continue
            if _EMAIL.match(text):
                kinds.add("email")
            elif _DIGITS.match(text) and len(text) >= 5:
                kinds.add("identifier")
            elif _PHONE.match(text) and sum(ch.isdigit() for ch in text) >= 7:
                kinds.add("phone")
            else:
                kinds.add("text")
        else:
            kinds.add("text")
    if not kinds:
        return "empty"
    if len(kinds) == 1:
        return kinds.pop()
    if kinds <= {"identifier", "phone"}:
        return "identifier"
    return "mixed"
