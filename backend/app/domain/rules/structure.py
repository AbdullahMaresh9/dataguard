"""Whole-row / whole-column deletion (structural edit): reference shifting and risk rules.

Pure functions. Deleting rows or columns moves every cell after them, so every reference to a
position (merged ranges, conditional-formatting and validation ranges, the autofilter, defined
names, hyperlinks, page breaks, selections) has to move with it. These helpers shift A1 references
exactly the way Excel does for the reference kinds we support; anything we cannot shift with
certainty (formulas, tables, drawings, comments, extension ranges, ...) blocks the deletion
instead of being guessed (owner decision: "safe" mode).
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.domain.entities.files import FileFormat, RiskFlag, RiskLevel
from app.domain.entities.structure import Axis
from app.domain.value_objects.cell import MAX_COLS, MAX_ROWS, column_index, column_letter

MAX_DELETE = 5_000  # rows or columns removed by one structural edit


class StructureBlockedError(Exception):
    """A reference that cannot be shifted with certainty: the deletion must not happen."""

    def __init__(self, reason: str, **params: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.params = params


def normalise_indexes(indexes: Iterable[int], axis: Axis) -> tuple[int, ...]:
    limit = MAX_ROWS if axis is Axis.ROW else MAX_COLS
    out = sorted(set(indexes))
    if not out:
        raise ValueError("nothing to delete")
    if out[0] < 1 or out[-1] > limit:
        raise ValueError("index outside the sheet")
    if len(out) > MAX_DELETE:
        raise ValueError("too many indexes")
    return tuple(out)


def shift_index(i: int, deleted: Sequence[int]) -> int | None:
    """New position of row/column ``i`` after deleting ``deleted`` (sorted); None if deleted."""
    pos = bisect_left(deleted, i)
    if pos < len(deleted) and deleted[pos] == i:
        return None
    return i - pos


def shift_span(lo: int, hi: int, deleted: Sequence[int]) -> tuple[int, int] | None:
    """New ``[lo, hi]`` after deleting ``deleted``; None when every index of the span is deleted."""
    a = bisect_left(deleted, lo)
    b = bisect_right(deleted, hi)
    if b - a == hi - lo + 1:
        return None
    return lo - a, hi - b


def restore_index(i: int, deleted: Sequence[int]) -> int:
    """Inverse of ``shift_index`` (undo): old position of the survivor now at ``i``."""
    old = i
    for d in deleted:  # sorted ascending: every deleted index at or before the running position
        if d <= old:
            old += 1
        else:
            break
    return old


_CORNER = re.compile(r"^(\$?)([A-Za-z]{1,3})?(\$?)([0-9]+)?$")


def _corner(part: str) -> tuple[str, str | None, str, int | None]:
    m = _CORNER.match(part)
    if m is None or (m.group(2) is None and m.group(4) is None):
        raise ValueError(part)
    if m.group(2) is None and m.group(1):  # "$5" is a row: the "$" belongs to the row
        return "", None, m.group(1), int(m.group(4))
    return m.group(1), m.group(2), m.group(3), int(m.group(4)) if m.group(4) else None


def _corner_text(c: tuple[str, str | None, str, int | None]) -> str:
    cabs, col, rabs, row = c
    return (
        f"{cabs if col else ''}{col or ''}{rabs if row is not None else ''}{row if row is not None else ''}"
    )


def shift_area(text: str, axis: Axis, deleted: Sequence[int]) -> str | None:
    """Shift one area ("B3", "$A$1:$C$9", "A:C", "$2:$4"); None when it is deleted entirely.

    Raises ``ValueError`` for text that is not a plain area.
    """
    first, sep, last = text.partition(":")
    c1 = _corner(first)
    c2 = _corner(last) if sep else c1
    if axis is Axis.ROW:
        lo, hi = c1[3], c2[3]
    else:
        lo = column_index(c1[1]) if c1[1] else None
        hi = column_index(c2[1]) if c2[1] else None
    if lo is None and hi is None:  # whole columns under a row deletion (or the reverse)
        return text
    if lo is None or hi is None:
        raise ValueError(text)
    span = shift_span(min(lo, hi), max(lo, hi), deleted)
    if span is None:
        return None
    new_lo, new_hi = span
    n1: tuple[str, str | None, str, int | None]
    n2: tuple[str, str | None, str, int | None]
    if axis is Axis.ROW:
        n1 = (c1[0], c1[1], c1[2], new_lo)
        n2 = (c2[0], c2[1], c2[2], new_hi)
    else:
        n1 = (c1[0], column_letter(new_lo), c1[2], c1[3])
        n2 = (c2[0], column_letter(new_hi), c2[2], c2[3])
    if not sep:
        return _corner_text(n1)
    return f"{_corner_text(n1)}:{_corner_text(n2)}"


def shift_sqref(sqref: str, axis: Axis, deleted: Sequence[int]) -> str:
    """Space-separated areas; the deleted ones are dropped ("" when none is left)."""
    out = []
    for part in sqref.split():
        moved = shift_area(part, axis, deleted)
        if moved is not None:
            out.append(moved)
    return " ".join(out)


def area_hits(text: str, axis: Axis, deleted: Sequence[int]) -> bool:
    """True when the area contains at least one deleted index (it shrinks or disappears)."""
    first, sep, last = text.partition(":")
    c1 = _corner(first)
    c2 = _corner(last) if sep else c1
    if axis is Axis.ROW:
        lo, hi = c1[3], c2[3]
    else:
        lo = column_index(c1[1]) if c1[1] else None
        hi = column_index(c2[1]) if c2[1] else None
    if lo is None or hi is None:
        return False
    a, b = min(lo, hi), max(lo, hi)
    return bisect_right(deleted, b) - bisect_left(deleted, a) > 0


# ------------------------------------------------------------------------------- defined names
_SHEET_PREFIX = r"(?:'(?:[^']|'')+'|[^\s!'(),;=+\-*/&<>^\"{}]+)"
_NAME_TOKEN = re.compile(
    r"^(" + _SHEET_PREFIX + r")!(\$?[A-Za-z]{0,3}\$?[0-9]*(?::\$?[A-Za-z]{0,3}\$?[0-9]*)?)$"
)


def _sheet_of(prefix: str) -> str:
    if prefix.startswith("'") and prefix.endswith("'"):
        return prefix[1:-1].replace("''", "'")
    return prefix


def mentions_sheet(text: str, sheet: str) -> bool:
    quoted = "'" + sheet.replace("'", "''") + "'!"
    return quoted in text or f"{sheet}!" in text


def shift_defined_name(text: str, sheet: str, axis: Axis, deleted: Sequence[int]) -> str | None:
    """New text of a defined name; None when it does not refer to the sheet (left untouched).

    Supported: a comma-separated list of plain areas ("'Data'!$A$1:$H$20", print titles
    "Data!$1:$2,Data!$A:$A"). Formulas, or an area that would be deleted entirely, raise
    ``StructureBlockedError`` — Excel would turn those into #REF! and we refuse instead.
    """
    if not mentions_sheet(text, sheet):
        return None
    tokens = text.split(",")
    out = []
    changed = False
    for token in tokens:
        m = _NAME_TOKEN.match(token.strip())
        if m is None:
            raise StructureBlockedError("defined_name_formula", name_text=text[:200])
        if _sheet_of(m.group(1)) != sheet:
            out.append(token)
            continue
        try:
            moved = shift_area(m.group(2), axis, deleted)
        except ValueError as exc:
            raise StructureBlockedError("defined_name_formula", name_text=text[:200]) from exc
        if moved is None:
            raise StructureBlockedError("defined_name_deleted", name_text=text[:200])
        if moved != m.group(2):
            changed = True
        out.append(f"{m.group(1)}!{moved}")
    return ",".join(out) if changed else None


# ------------------------------------------------------------------------------------ risk rules
_SHEET_BLOCKERS: tuple[tuple[str, str], ...] = (
    ("tableRelIds", "STRUCT_TABLE"),
    ("drawing", "STRUCT_DRAWING"),
    ("legacyDrawing", "STRUCT_COMMENTS"),
    ("oleObjects", "STRUCT_OBJECTS"),
    ("controls", "STRUCT_OBJECTS"),
    ("x14ConditionalFormatting", "STRUCT_EXTENSIONS"),
    ("x14DataValidation", "STRUCT_EXTENSIONS"),
    ("sparklines", "STRUCT_EXTENSIONS"),
)


def assess_structure(
    fmt: FileFormat,
    sheet_name: str,
    features: Mapping[str, Any],
    workbook: Mapping[str, Any],
    axis: Axis,
    deleted: Sequence[int],
    header_row: int | None,
    non_empty_cells: int,
) -> list[RiskFlag]:
    """Findings known from the stored facts (the writer adds exact XML-level ones in its dry run)."""
    flags: list[RiskFlag] = []

    def add(code: str, level: RiskLevel, **params: Any) -> None:
        key = "".join(w.capitalize() if i else w.lower() for i, w in enumerate(code.split("_")))
        flags.append(RiskFlag(code, level, f"risk.structure.{key}", sheet=sheet_name, params=params))

    if fmt is FileFormat.XLS:
        add("STRUCT_XLS", RiskLevel.BLOCK)
        return flags
    if fmt is not FileFormat.CSV:
        if int(workbook.get("formulaCount", 0) or 0) > 0:
            add("STRUCT_FORMULAS", RiskLevel.BLOCK, count=int(workbook.get("formulaCount", 0)))
        if workbook.get("pivotCaches"):
            add("STRUCT_PIVOT", RiskLevel.BLOCK)
        seen: set[str] = set()
        for key, code in _SHEET_BLOCKERS:
            if features.get(key) and code not in seen:
                seen.add(code)
                add(code, RiskLevel.BLOCK)
        if features.get("protected"):
            add("STRUCT_PROTECTED", RiskLevel.WARN)
        merges = [m for m in features.get("mergeCells", []) or [] if m]
        hit = 0
        for m in merges:
            try:
                if area_hits(m, axis, deleted):
                    hit += 1
            except ValueError:
                continue
        if hit:
            add("STRUCT_MERGE_SHRINK", RiskLevel.WARN, count=hit)
    if axis is Axis.ROW and header_row is not None and header_row in deleted:
        add("STRUCT_HEADER_DELETED", RiskLevel.WARN, row=header_row)
    if non_empty_cells:
        add("STRUCT_VALUES_REMOVED", RiskLevel.WARN, count=non_empty_cells)
    return flags


# ------------------------------------------------------------------ CF / validation formulas
_F_STRING = re.compile(r'"(?:[^"]|"")*"')
_F_TOKEN = re.compile(
    r"(?P<ref>(?<![A-Za-z0-9_.$])(\$?)([A-Za-z]{1,3})(\$?)([0-9]{1,7})(?![A-Za-z0-9_(!]))"
    r"|(?P<name>[A-Za-z_\\][A-Za-z0-9_.]*)(?P<call>\s*\()?"
)
_F_LITERALS = frozenset({"TRUE", "FALSE"})


def _first_area_anchor(sqref: str, axis: Axis, deleted: Sequence[int]) -> tuple[int, int]:
    """(old top, old first surviving index) of the first area of ``sqref`` on ``axis``."""
    first = sqref.split()[0]
    corners = [_corner(p) for p in first.split(":")]
    if axis is Axis.ROW:
        nums = [c[3] for c in corners]
    else:
        nums = [column_index(c[1]) if c[1] else None for c in corners]
    if any(n is None for n in nums):
        raise StructureBlockedError("formula_anchor")
    lo, hi = min(n for n in nums if n is not None), max(n for n in nums if n is not None)
    pos = bisect_left(deleted, lo)
    anchor = lo
    while pos < len(deleted) and deleted[pos] == anchor:
        anchor += 1
        pos += 1
    if anchor > hi:
        raise StructureBlockedError("formula_anchor")
    return lo, anchor


def shift_formula(text: str, sqref: str, axis: Axis, deleted: Sequence[int]) -> str:
    """Move the A1 references of a conditional-formatting / validation formula like Excel does.

    Relative references are read from the first cell of the range (``sqref``); the formula is
    re-anchored at the range's new first cell. Anything else that could hold a position (names,
    other sheets, structured or whole-row/column references) raises ``StructureBlockedError``.
    """
    if any(ch in text for ch in "!['") or re.search(
        r"[A-Za-z$]+:\$?[A-Za-z]+(?![0-9])|\b[0-9]+:[0-9]+\b", text
    ):
        raise StructureBlockedError("formula_reference")
    top, anchor = _first_area_anchor(sqref, axis, deleted)
    offset = anchor - top
    out: list[str] = []
    cursor = 0
    strings = [(m.start(), m.end()) for m in _F_STRING.finditer(text)]

    def in_string(i: int) -> bool:
        return any(a <= i < b for a, b in strings)

    for m in _F_TOKEN.finditer(text):
        if in_string(m.start()):
            continue
        if m.group("name") is not None:
            if m.group("call") or m.group("name").upper() in _F_LITERALS:
                continue
            raise StructureBlockedError("formula_name", name=m.group("name")[:40])
        d_col, col, d_row, row = m.group(2), m.group(3), m.group(4), int(m.group(5))
        if axis is Axis.ROW:
            target = row if d_row else row + offset
            new = shift_index(target, deleted)
            if new is None:
                raise StructureBlockedError("formula_deleted_ref")
            row = new
        else:
            c = column_index(col)
            target = c if d_col else c + offset
            new = shift_index(target, deleted)
            if new is None:
                raise StructureBlockedError("formula_deleted_ref")
            col = column_letter(new)
        out.append(text[cursor : m.start()])
        out.append(f"{d_col}{col}{d_row}{row}")
        cursor = m.end()
    out.append(text[cursor:])
    return "".join(out)
