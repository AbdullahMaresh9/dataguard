"""Whole-row / whole-column deletion (structural edit): specification and writer report."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Axis(StrEnum):
    ROW = "row"
    COL = "col"


@dataclass(frozen=True, slots=True)
class StructureSpec:
    axis: Axis
    deleted: tuple[int, ...]  # sorted, unique, 1-based
    sheet_name: str
    part: str | None = None  # worksheet part (OOXML)
    main_part: str | None = None
    csv_dialect: dict[str, Any] | None = None


@dataclass(slots=True)
class StructureReport:
    blockers: list[dict[str, Any]] = field(default_factory=list)
    adjustments: dict[str, int] = field(default_factory=dict)
    changed_parts: list[str] = field(default_factory=list)
    expected: dict[str, Any] = field(default_factory=dict)  # features the verifier must find
    removed_cells: int = 0

    def block(self, reason: str, **params: Any) -> None:
        item = {"reason": reason, **params}
        if item not in self.blockers:
            self.blockers.append(item)

    def count(self, key: str, n: int = 1) -> None:
        self.adjustments[key] = self.adjustments.get(key, 0) + n


@dataclass(frozen=True, slots=True)
class StructureEditInfo:
    id: str
    file_id: str
    worksheet_id: str
    axis: Axis
    indexes: tuple[int, ...]
    status: str
    created_at: str
    undoable: bool
    report: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RemovedPreview:
    """What a deletion would take away, read from the records (not from the file)."""

    non_empty_cells: int
    records: int  # rows: records deleted; columns: records that lose at least one value
    headers: tuple[str, ...]  # columns: header text of each deleted column
    samples: tuple[tuple[int, tuple[str, ...]], ...]  # (row or column, a few display values)
