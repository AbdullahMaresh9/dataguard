"""Reconciliation DTOs (API_CONTRACTS.md §11)."""

from __future__ import annotations

from typing import Any, Literal, get_args

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.api.schemas.matching import RecordValuesDto
from app.domain.entities.reconciliation import (
    ItemStatus,
    ReconciliationSession,
    ReconItem,
    ReconItemView,
)
from app.domain.rules.reconcile import Category, CellState

CategoryDto = Literal[
    "only_source", "only_target", "identical", "partial", "missing_fields", "conflict", "duplicate"
]
ItemStatusDto = Literal["open", "resolved", "applied", "skipped"]
CellStateDto = Literal["equal", "different", "missing_left", "missing_right", "both_missing"]

assert set(get_args(CategoryDto)) == {c.value for c in Category}
assert set(get_args(ItemStatusDto)) == {s.value for s in ItemStatus}
assert set(get_args(CellStateDto)) == {s.value for s in CellState}


class FieldPairDto(ApiModel):
    left_col: int
    right_col: int
    header: str | None


class ReconciliationSessionDto(ApiModel):
    id: str
    run_id: str
    source_worksheet_id: str
    target_worksheet_id: str
    fields: list[FieldPairDto]
    categories: dict[str, int]
    status_counts: dict[str, int]
    items: int
    created_at: str

    @classmethod
    def of(cls, s: ReconciliationSession) -> ReconciliationSessionDto:
        stats: dict[str, Any] = s.stats
        return cls(
            id=s.id,
            run_id=s.run_id,
            source_worksheet_id=s.source_worksheet_id,
            target_worksheet_id=s.target_worksheet_id,
            fields=[
                FieldPairDto(left_col=f.left_col, right_col=f.right_col, header=f.header) for f in s.fields
            ],
            categories={str(k): int(v) for k, v in stats.get("categories", {}).items()},
            status_counts=s.status_counts,
            items=int(stats.get("items", 0)),
            created_at=s.created_at,
        )


class ReconItemDto(ApiModel):
    id: str
    session_id: str
    seq: int
    category: CategoryDto
    left_record_uid: str | None
    right_record_uid: str | None
    left_row: int | None
    right_row: int | None
    candidate_id: str | None
    group_id: str | None
    score: float | None
    status: ItemStatusDto
    operation_id: str | None

    @classmethod
    def of(cls, i: ReconItem) -> ReconItemDto:
        return cls(
            id=i.id,
            session_id=i.session_id,
            seq=i.seq,
            category=i.category.value,
            left_record_uid=i.left_uid,
            right_record_uid=i.right_uid,
            left_row=i.left_row,
            right_row=i.right_row,
            candidate_id=i.candidate_id,
            group_id=i.group_id,
            score=i.score,
            status=i.status.value,
            operation_id=i.operation_id,
        )


class ReconItemViewDto(ApiModel):
    item: ReconItemDto
    left: RecordValuesDto | None
    right: RecordValuesDto | None
    states: list[CellStateDto]  # one per session field, current values

    @classmethod
    def of(cls, v: ReconItemView) -> ReconItemViewDto:
        return cls(
            item=ReconItemDto.of(v.item),
            left=RecordValuesDto.of(v.left) if v.left else None,
            right=RecordValuesDto.of(v.right) if v.right else None,
            states=[s.value for s in v.states],
        )


class ReconItemPage(ApiModel):
    items: list[ReconItemViewDto]
    next_cursor: str | None


class ItemStatusRequest(ApiModel):
    status: Literal["open", "skipped"]
    reason: str | None = Field(default=None, max_length=500)
