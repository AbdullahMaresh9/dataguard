"""Field-level comparison, merge planning and reconciliation categories (FR-07, FR-08; pure).

Two records are compared field by field over *field pairs*: the same column in one sheet, or the
mapped columns of two sheets (the matching profile's fields plus columns with the same header).

A merge or reconcile operation writes only the cells of ONE record (the primary / the record being
corrected) with values taken from the other record, field by field (BR-06, BR-08):

* ``merge_fields`` is strict: every field whose values differ needs an explicit source, otherwise
  the operation is refused with UNRESOLVED_CONFLICT and nothing changes.
* ``reconcile_apply`` writes only the fields the user selected; the rest stay unchanged.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from app.domain.value_objects.cell import EMPTY, CellValue

MAX_FIELDS = 512  # widest row compared field by field


class CellState(StrEnum):
    EQUAL = "equal"
    DIFFERENT = "different"
    MISSING_LEFT = "missing_left"  # empty on the left / primary record only
    MISSING_RIGHT = "missing_right"
    BOTH_MISSING = "both_missing"


class Category(StrEnum):
    """Reconciliation categories (FR-08.02)."""

    ONLY_SOURCE = "only_source"
    ONLY_TARGET = "only_target"
    IDENTICAL = "identical"
    PARTIAL = "partial"  # similar, with differing values
    MISSING_FIELDS = "missing_fields"  # equal where both have a value, some values missing
    CONFLICT = "conflict"
    DUPLICATE = "duplicate"  # part of a group with several records on one side


class SourceKind(StrEnum):
    PRIMARY = "primary"  # keep the written record's own value (no change)
    SECONDARY = "secondary"  # take the other record's value
    CUSTOM = "custom"  # a value typed by the user


@dataclass(frozen=True, slots=True)
class FieldPair:
    left_col: int  # the primary / source-side column
    right_col: int
    header: str | None


@dataclass(frozen=True, slots=True)
class FieldSource:
    col: int  # column of the written record
    source: SourceKind
    other_col: int | None = None  # column of the other record (default: its field pair)
    value: CellValue | None = None  # CUSTOM only


@dataclass(frozen=True, slots=True)
class PlannedCell:
    col: int
    old: CellValue | None
    new: CellValue
    source: SourceKind
    other_col: int | None


@dataclass(frozen=True, slots=True)
class TransferPlan:
    cells: tuple[PlannedCell, ...]
    unresolved: tuple[int, ...]  # differing fields with no source (strict mode)

    @property
    def destructive(self) -> bool:
        """True when a non-empty value is overwritten or cleared."""
        return any(not is_empty(c.old) for c in self.cells)


def is_empty(v: CellValue | None) -> bool:
    return v is None or v.is_empty or (v.t == "s" and not v.raw.strip())


def _content(v: CellValue) -> CellValue:
    """The comparable/copyable content of a cell: formulas count by their cached value."""
    if v.t == "f":
        return v.cached if v.cached is not None else EMPTY
    return v


def cell_state(left: CellValue | None, right: CellValue | None) -> CellState:
    le, re_ = is_empty(left), is_empty(right)
    if le and re_:
        return CellState.BOTH_MISSING
    if le:
        return CellState.MISSING_LEFT
    if re_:
        return CellState.MISSING_RIGHT
    assert left is not None and right is not None
    a, b = _content(left), _content(right)
    if a.t == "s" and b.t == "s":
        return CellState.EQUAL if a.raw.strip() == b.raw.strip() else CellState.DIFFERENT
    return CellState.EQUAL if (a.t, a.raw) == (b.t, b.raw) else CellState.DIFFERENT


def header_key(header: str | None) -> str | None:
    if header is None:
        return None
    key = " ".join(header.split()).casefold()
    return key or None


def field_pairs(
    left_headers: Mapping[int, str | None],
    right_headers: Mapping[int, str | None],
    same_sheet: bool,
    mapped: Iterable[tuple[int, int]] = (),
) -> tuple[FieldPair, ...]:
    """Columns compared between two records. One sheet: every column with itself. Two sheets:
    the matching profile's mapped columns first, then the remaining columns with equal headers.
    Each column takes part in at most one pair."""
    if same_sheet:
        cols = sorted(set(left_headers) | set(right_headers))[:MAX_FIELDS]
        return tuple(FieldPair(c, c, left_headers.get(c) or right_headers.get(c)) for c in cols)
    pairs: list[FieldPair] = []
    used_l: set[int] = set()
    used_r: set[int] = set()
    for lc, rc in mapped:
        if lc in used_l or rc in used_r:
            continue
        pairs.append(FieldPair(lc, rc, left_headers.get(lc) or right_headers.get(rc)))
        used_l.add(lc)
        used_r.add(rc)
    by_header: dict[str, int] = {}
    for rc in sorted(right_headers):
        key = header_key(right_headers[rc])
        if key is not None and rc not in used_r:
            by_header.setdefault(key, rc)
    for lc in sorted(left_headers):
        key = header_key(left_headers[lc])
        rc_match = by_header.get(key) if key is not None else None
        if lc in used_l or rc_match is None or rc_match in used_r:
            continue
        pairs.append(FieldPair(lc, rc_match, left_headers[lc]))
        used_l.add(lc)
        used_r.add(rc_match)
    pairs.sort(key=lambda p: p.left_col)
    return tuple(pairs[:MAX_FIELDS])


def at(values: Sequence[CellValue | None], col: int) -> CellValue | None:
    return values[col - 1] if 0 < col <= len(values) else None


def diff(
    pairs: Sequence[FieldPair],
    left: Sequence[CellValue | None],
    right: Sequence[CellValue | None],
) -> list[CellState]:
    return [cell_state(at(left, p.left_col), at(right, p.right_col)) for p in pairs]


def categorize(states: Sequence[CellState], conflicting: bool) -> Category:
    """Category of a matched pair from its field states; ``conflicting`` comes from the matching
    run (a conflict field differs, ADR-020)."""
    if conflicting:
        return Category.CONFLICT
    if any(s is CellState.DIFFERENT for s in states):
        return Category.PARTIAL
    if any(s in (CellState.MISSING_LEFT, CellState.MISSING_RIGHT) for s in states):
        return Category.MISSING_FIELDS
    return Category.IDENTICAL


def copy_value(v: CellValue | None) -> CellValue:
    """A value taken from another record: content only (the target cell keeps its own style);
    formulas are copied as their cached value, never as a formula referring to another sheet."""
    if v is None:
        return EMPTY
    content = _content(v)
    return replace(content, style=None, rich=False, formula=None, cached=None, kind=None)


def plan_transfer(
    pairs: Sequence[FieldPair],
    written: Sequence[CellValue | None],
    other: Sequence[CellValue | None],
    sources: Sequence[FieldSource],
    strict: bool,
) -> TransferPlan:
    """Cells to write into ``written`` (the primary record in a merge, the corrected record in a
    reconciliation). ``pairs`` are oriented written -> other (``left_col`` = written column)."""
    by_col = {p.left_col: p for p in pairs}
    chosen = {s.col: s for s in sources}
    cells: list[PlannedCell] = []
    for src in sources:
        old = at(written, src.col)
        if src.source is SourceKind.PRIMARY:
            continue
        if src.source is SourceKind.CUSTOM:
            new = src.value if src.value is not None else EMPTY
            other_col = None
        else:
            pair = by_col.get(src.col)
            other_col = src.other_col if src.other_col is not None else (pair.right_col if pair else None)
            if other_col is None:
                raise ValueError(f"no column of the other record for column {src.col}")
            new = copy_value(at(other, other_col))
        if cell_state(old, new) in (CellState.EQUAL, CellState.BOTH_MISSING):
            continue  # nothing to write
        cells.append(PlannedCell(src.col, old, new, src.source, other_col))
    unresolved: list[int] = []
    if strict:
        for p in pairs:
            if p.left_col in chosen:
                continue
            state = cell_state(at(written, p.left_col), at(other, p.right_col))
            # A value only on the written side is kept as is; a value only on the other side, or
            # two different values, need a decision.
            if state in (CellState.DIFFERENT, CellState.MISSING_LEFT):
                unresolved.append(p.left_col)
    return TransferPlan(tuple(cells), tuple(unresolved))
