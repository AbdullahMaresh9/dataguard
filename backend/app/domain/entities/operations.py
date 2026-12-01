"""Operations on cell values (API_CONTRACTS.md §10; Phase 3 implements ``cell_set``)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.domain.entities.files import RiskFlag
from app.domain.value_objects.cell import CellValue


class OperationStatus(StrEnum):
    PREVIEWED = "previewed"  # waiting for approval; no cell has changed yet
    APPLIED = "applied"
    COMMITTED = "committed"
    FAILED = "failed"
    REVERTED = "reverted"
    REJECTED = "rejected"


# Writes cells (surgical patch of the primary/target record only, SCOPE §4).
CELL_OP_TYPES = frozenset({"cell_set", "cleaning_apply", "merge_fields", "reconcile_apply"})
# Decisions recorded for the audit trail only: no cell changes, no undo entry.
DECISION_OP_TYPES = frozenset({"keep_both", "mark_ignored", "choose_primary"})


@dataclass(frozen=True, slots=True)
class RecordView:
    uid: str
    worksheet_id: str
    row: int
    original: tuple[CellValue | None, ...]
    current: tuple[CellValue | None, ...]

    def current_at(self, col: int) -> CellValue | None:
        return self.current[col - 1] if 0 < col <= len(self.current) else None

    def original_at(self, col: int) -> CellValue | None:
        return self.original[col - 1] if 0 < col <= len(self.original) else None


@dataclass(frozen=True, slots=True)
class NewOperationItem:
    file_id: str
    worksheet_id: str
    sheet_name: str
    record_uid: str
    row: int
    col: int
    old: CellValue | None
    new: CellValue


@dataclass(frozen=True, slots=True)
class NewOperation:
    op_type: str
    reason: str | None
    items: tuple[NewOperationItem, ...]
    acknowledged: tuple[RiskFlag, ...] = ()
    # Phase 5: cleaning proposals applied by this operation (marked ``applied`` in the same
    # transaction) and validation issues it fixes (marked ``resolved``).
    proposal_ids: tuple[str, ...] = ()
    issue_ids: tuple[str, ...] = ()
    # Phase 7: overwrites non-empty cells (merge/reconcile) -> preview + approval first.
    destructive: bool = False
    group_id: str | None = None  # merge_fields: the match group it resolves
    primary_record_uid: str | None = None
    reconciliation_item_ids: tuple[str, ...] = ()
    context: dict[str, Any] | None = None  # who/what the values came from (FR-09.06)


@dataclass(frozen=True, slots=True)
class OperationFilter:
    status: str | None = None
    op_type: str | None = None
    file_id: str | None = None


@dataclass(frozen=True, slots=True)
class Operation:
    id: str
    seq: int
    op_type: str
    status: str
    approval: str
    reason: str | None
    file_id: str | None
    item_count: int
    created_at: str
    revision: int
    save_id: str | None = None
    destructive: bool = False
    applied_at: str | None = None


@dataclass(frozen=True, slots=True)
class PendingItem:
    id: str
    operation_id: str
    worksheet_id: str
    sheet_index: int
    record_uid: str
    row: int
    col: int
    new: CellValue
