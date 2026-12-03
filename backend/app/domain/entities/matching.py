"""Matching profiles, runs, groups and candidates (DATABASE.md §4.5, API_CONTRACTS.md §9)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.domain.entities.quality import RunStatus
from app.domain.rules.matching import (
    Blocking,
    GroupType,
    MatchClass,
    MatchField,
    MissingPolicy,
    Thresholds,
)
from app.domain.rules.reconcile import FieldPair
from app.domain.value_objects.cell import CellValue


class GroupStatus(StrEnum):
    OPEN = "open"
    IGNORED = "ignored"
    KEPT_BOTH = "kept_both"  # the records are different entities: keep both (a decision only)
    RESOLVED = "resolved"  # fields merged into the primary record (``merge_fields``)


class CandidateStatus(StrEnum):
    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class GroupAction(StrEnum):
    IGNORE = "ignore"
    REOPEN = "reopen"
    CONFIRM_PAIR = "confirm_pair"
    REJECT_PAIR = "reject_pair"
    RESET_PAIR = "reset_pair"
    KEEP_BOTH = "keep_both"
    CHOOSE_PRIMARY = "choose_primary"  # needs ``recordUid``; ``reopen`` clears it


@dataclass(frozen=True, slots=True)
class ProfileInput:
    name: str
    description: str | None
    source_worksheet_id: str
    target_worksheet_id: str | None  # None = within the source sheet (self match)
    fields: tuple[MatchField, ...]
    thresholds: Thresholds = field(default_factory=Thresholds)
    blocking: Blocking = field(default_factory=Blocking)
    missing_policy: MissingPolicy = MissingPolicy.SKIP


@dataclass(frozen=True, slots=True)
class MatchingProfile:
    id: str
    name: str
    description: str | None
    purpose: str
    source_worksheet_id: str
    target_worksheet_id: str | None
    fields: tuple[MatchField, ...]
    thresholds: Thresholds
    blocking: Blocking
    missing_policy: MissingPolicy
    version: int
    updated_at: str


@dataclass(frozen=True, slots=True)
class MatchingRun:
    id: str
    profile_id: str | None
    profile_name: str
    status: RunStatus
    job_id: str | None
    source_worksheet_id: str
    target_worksheet_id: str | None
    stats: dict[str, Any]
    started_at: str
    finished_at: str | None
    field_map: tuple[tuple[int, int], ...] = ()  # (source col, target col) of the profile fields
    # Phase 8.1: cells edited / rows or columns deleted in its sheets after the run finished.
    stale_reasons: tuple[str, ...] = ()

    @property
    def stale(self) -> bool:
        return bool(self.stale_reasons)


@dataclass(frozen=True, slots=True)
class NewCandidate:
    left_uid: str
    right_uid: str
    left_row: int
    right_row: int
    score: float
    coverage: float
    classification: MatchClass
    reasons: list[dict[str, Any]]
    flags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NewGroup:
    group_type: GroupType
    classification: MatchClass
    max_score: float
    min_pair_score: float
    left_count: int
    right_count: int
    candidates: tuple[NewCandidate, ...]
    cohesion: str | None = None  # duplicate clusters of 3+ records: "ok" / "low_cohesion"


@dataclass(frozen=True, slots=True)
class Side:
    file_id: str
    worksheet_id: str
    sheet: str
    row: int
    ref: str  # "A{row}" — the row as a whole
    record_uid: str


@dataclass(frozen=True, slots=True)
class Candidate:
    id: str
    group_id: str
    left: Side
    right: Side
    score: float
    coverage: float
    classification: MatchClass
    reasons: list[dict[str, Any]]
    flags: tuple[str, ...]
    status: CandidateStatus


@dataclass(frozen=True, slots=True)
class MatchGroup:
    id: str
    run_id: str
    seq: int
    group_type: GroupType
    classification: MatchClass
    max_score: float
    min_pair_score: float
    left_count: int
    right_count: int
    candidate_count: int
    status: GroupStatus
    best: Candidate | None
    cohesion: str | None = None
    primary_record_uid: str | None = None
    status_reason: str | None = None
    decision_op_id: str | None = None


@dataclass(frozen=True, slots=True)
class GroupFilter:
    classification: MatchClass | None = None
    status: GroupStatus | None = None
    group_type: GroupType | None = None


@dataclass(frozen=True, slots=True)
class GroupCounts:
    by_classification: dict[str, int]
    by_group_type: dict[str, int]
    by_status: dict[str, int]
    candidates_by_status: dict[str, int]


@dataclass(frozen=True, slots=True)
class RecordValues:
    uid: str
    worksheet_id: str
    row: int
    values: tuple[CellValue | None, ...]


@dataclass(frozen=True, slots=True)
class GroupDetail:
    group: MatchGroup
    candidates: tuple[Candidate, ...]
    records: tuple[RecordValues, ...]
    # Compared columns (left = the run's source sheet), so the merge view and the server agree.
    fields: tuple[FieldPair, ...] = ()
    changed_records: tuple[str, ...] = ()  # records changed after the run: decisions blocked


@dataclass(frozen=True, slots=True)
class TemplateField:
    """A comparison field kept by header name (Phase 8.1 rule templates)."""

    source_header: str
    target_header: str
    settings: dict[str, Any]  # field_dict() without the column numbers


@dataclass(frozen=True, slots=True)
class MatchingTemplate:
    id: str
    name: str
    purpose: str
    fields: tuple[TemplateField, ...]
    settings: dict[str, Any]  # thresholds, blocking (keys by header), missingPolicy
    source_profile_id: str | None
    use_count: int
    updated_at: str
