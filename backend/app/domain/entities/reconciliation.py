"""Reconciliation of two sheets (FR-08): a session built from a two-file matching run."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.domain.entities.matching import RecordValues
from app.domain.rules.reconcile import Category, CellState, FieldPair


class ItemStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"  # nothing to do (identical)
    APPLIED = "applied"  # a reconcile_apply operation corrected it
    SKIPPED = "skipped"  # left unchanged on purpose (BR-08)


@dataclass(frozen=True, slots=True)
class ReconciliationSession:
    id: str
    run_id: str
    source_worksheet_id: str
    target_worksheet_id: str
    fields: tuple[FieldPair, ...]
    stats: dict[str, Any]  # category -> count at build time
    status_counts: dict[str, int]  # status -> count now
    created_at: str


@dataclass(frozen=True, slots=True)
class ReconItem:
    id: str
    session_id: str
    seq: int
    category: Category
    left_uid: str | None
    right_uid: str | None
    left_row: int | None
    right_row: int | None
    candidate_id: str | None
    group_id: str | None
    score: float | None
    status: ItemStatus
    operation_id: str | None


@dataclass(frozen=True, slots=True)
class ReconItemView:
    """An item with the *current* values of both records and the live per-field diff."""

    item: ReconItem
    left: RecordValues | None
    right: RecordValues | None
    states: tuple[CellState, ...]


@dataclass(frozen=True, slots=True)
class ItemFilter:
    category: Category | None = None
    status: ItemStatus | None = None
