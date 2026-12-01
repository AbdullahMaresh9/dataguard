"""Operations on cell values (API_CONTRACTS.md §10; Phase 3 implements ``cell_set``)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.domain.entities.files import RiskFlag
from app.domain.value_objects.cell import CellValue


class OperationStatus(StrEnum):
    APPLIED = "applied"
    COMMITTED = "committed"
    FAILED = "failed"
    REVERTED = "reverted"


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
