"""Validation of grid view specs and the search helpers (API_CONTRACTS.md §6)."""

from __future__ import annotations

import re

from app.domain.entities.editing import NUMERIC_OPS, VALUE_FREE_OPS, ViewSpec
from app.domain.errors import ValidationFailedError
from app.domain.rules.excel_dates import iso_to_serial
from app.domain.rules.search import fold
from app.domain.value_objects.cell import CellValue

MAX_SORT_KEYS = 3
MAX_FILTERS = 10
MAX_TEXT = 200
_NUMBER = re.compile(r"^-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")
_TOKEN = re.compile(r"\w+", re.UNICODE)


def _bad(field: str, reason: str) -> ValidationFailedError:
    return ValidationFailedError("invalid view", {"field": field, "reason": reason})


def numeric_operand(value: str, date1904: bool) -> float | None:
    """A filter operand as a number: plain numbers, or ISO dates as Excel serials."""
    v = value.strip()
    if _NUMBER.match(v):
        return float(v)
    try:
        return float(iso_to_serial(v, date1904))
    except ValueError:
        return None


def validate_spec(spec: ViewSpec, max_col: int, date1904: bool) -> None:
    if len(spec.sort) > MAX_SORT_KEYS:
        raise _bad("sort", "too_many")
    if len(spec.filters) > MAX_FILTERS:
        raise _bad("filters", "too_many")
    limit = max(max_col, 1)
    seen: set[int] = set()
    for key in spec.sort:
        if not 1 <= key.col <= limit:
            raise _bad("sort", "column_out_of_range")
        if key.col in seen:
            raise _bad("sort", "duplicate_column")
        seen.add(key.col)
    for f in spec.filters:
        if not 1 <= f.col <= limit:
            raise _bad("filters", "column_out_of_range")
        if len(f.value) > MAX_TEXT:
            raise _bad("filters", "value_too_long")
        if f.op not in VALUE_FREE_OPS and not f.value.strip():
            raise _bad("filters", "value_required")
        if f.op in NUMERIC_OPS and numeric_operand(f.value, date1904) is None:
            raise _bad("filters", "not_a_number")
    if spec.search is not None:
        if len(spec.search) > MAX_TEXT:
            raise _bad("search", "too_long")
        if fts_query(spec.search) is None:
            raise _bad("search", "empty")


def normalize_search(text: str) -> str:
    """Same folding as ``rules.search.search_text`` (Arabic rules + NFKC + casefold + one space)."""
    return fold(text)


def fts_query(text: str) -> str | None:
    """FTS5 query: every token must appear, each as a prefix (``"abc"* "12"*``)."""
    tokens = _TOKEN.findall(normalize_search(text))
    if not tokens:
        return None
    return " ".join('"' + t.replace('"', '""') + '"*' for t in tokens[:16])


def cell_text(cell: CellValue | None) -> str:
    if cell is None or cell.is_empty:
        return ""
    base = cell.cached if cell.t == "f" and cell.cached is not None else cell
    return base.raw


def cell_matches(cell: CellValue | None, query: str) -> bool:
    """True when the folded cell text contains every token of the folded query."""
    text = normalize_search(cell_text(cell))
    if not text:
        return False
    tokens = _TOKEN.findall(normalize_search(query))
    return bool(tokens) and all(t in text for t in tokens)
