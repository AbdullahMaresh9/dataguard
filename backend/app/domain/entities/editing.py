"""Grid views, search and the undo/redo history (API_CONTRACTS.md §6, §11; ADR-037)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from app.domain.entities.operations import Operation


class FilterOp(StrEnum):
    CONTAINS = "contains"
    NOT_CONTAINS = "notContains"
    EQUALS = "equals"
    NOT_EQUAL = "notEqual"
    STARTS_WITH = "startsWith"
    ENDS_WITH = "endsWith"
    BLANK = "blank"
    NOT_BLANK = "notBlank"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"


VALUE_FREE_OPS = frozenset({FilterOp.BLANK, FilterOp.NOT_BLANK})
NUMERIC_OPS = frozenset({FilterOp.GT, FilterOp.GTE, FilterOp.LT, FilterOp.LTE})


@dataclass(frozen=True, slots=True)
class SortKey:
    col: int
    desc: bool = False


@dataclass(frozen=True, slots=True)
class ColumnFilter:
    col: int
    op: FilterOp
    value: str = ""


@dataclass(frozen=True, slots=True)
class ViewSpec:
    """Empty spec = the sheet in its natural row order (every row, header included)."""

    sort: tuple[SortKey, ...] = ()
    filters: tuple[ColumnFilter, ...] = ()
    search: str | None = None
    edited_only: bool = False

    @property
    def natural(self) -> bool:
        return not (self.sort or self.filters or self.search or self.edited_only)


@dataclass(frozen=True, slots=True)
class ViewInfo:
    id: str
    worksheet_id: str
    row_count: int
    spec: ViewSpec = field(default_factory=ViewSpec)


@dataclass(frozen=True, slots=True)
class LocateResult:
    row: int
    col: int
    record_uid: str | None
    view_index: int | None  # None: the row is not part of the view (filtered out / not a record)


@dataclass(frozen=True, slots=True)
class SearchHit:
    record_uid: str
    row: int
    col: int
    ref: str
    text: str


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    operation_id: str
    op_type: str
    file_id: str | None
    file_name: str | None
    item_count: int
    created_at: str
    saved: bool  # its cells are in the current version: undo/redo writes a compensation


@dataclass(frozen=True, slots=True)
class HistoryState:
    undo: tuple[HistoryEntry, ...]
    redo: tuple[HistoryEntry, ...]
    revision: int


@dataclass(frozen=True, slots=True)
class HistoryStepResult:
    """Outcome of one undo/redo: the user operation moved and, after a save, the compensation."""

    operation: Operation
    direction: str  # "undo" | "redo"
    mode: str  # "reverted" (record store only, nothing saved yet) | "compensation"
    compensation_id: str | None
    file_id: str | None
    cells: int
    revision: int
