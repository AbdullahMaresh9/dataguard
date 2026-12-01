"""Data quality entities: canonical fields, column mappings, validation and cleaning profiles, runs,
issues and proposals (SRS FR-04/FR-05, DATABASE.md §4.2-4.4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.domain.value_objects.cell import CellValue


class SemanticType(StrEnum):
    IDENTIFIER = "identifier"
    NAME = "name"
    PHONE = "phone"
    EMAIL = "email"
    DATE = "date"
    NUMBER = "number"
    TEXT = "text"
    CATEGORY = "category"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


class IssueStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    IGNORED = "ignored"
    SUPERSEDED = "superseded"


class ProposalStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    APPLIED = "applied"
    REVERTED = "reverted"
    STALE = "stale"


@dataclass(frozen=True, slots=True)
class CanonicalField:
    id: str
    key: str
    label_ar: str
    label_en: str | None
    semantic_type: SemanticType


@dataclass(frozen=True, slots=True)
class ColumnRef:
    worksheet_id: str
    col: int


@dataclass(frozen=True, slots=True)
class ColumnMapping:
    worksheet_id: str
    col: int
    field_id: str
    field_key: str


@dataclass(frozen=True, slots=True)
class RuleTarget:
    """A rule applies to a canonical field (every mapped column) or to one column; neither = every
    column of the sheets in the run's scope (only for sheet-wide rules)."""

    field_id: str | None = None
    column: ColumnRef | None = None

    def to_dict(self) -> dict[str, Any] | None:
        if self.field_id is not None:
            return {"fieldId": self.field_id}
        if self.column is not None:
            return {"worksheetId": self.column.worksheet_id, "col": self.column.col}
        return None

    @staticmethod
    def from_dict(data: dict[str, Any]) -> RuleTarget:
        column = ColumnRef(str(data["worksheetId"]), int(data["col"])) if data.get("worksheetId") else None
        return RuleTarget(data.get("fieldId"), column)


# ------------------------------------------------------------------------------------- validation
@dataclass(frozen=True, slots=True)
class ValidationRuleDef:
    id: str
    rule_type: str
    scope: str  # file | sheet | column | row | cell
    target: RuleTarget
    params: dict[str, Any]
    severity: str
    enabled: bool
    order: int


@dataclass(frozen=True, slots=True)
class NewValidationRule:
    rule_type: str
    scope: str
    target: RuleTarget
    params: dict[str, Any]
    severity: str
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class ValidationProfile:
    id: str
    name: str
    description: str | None
    is_default: bool
    version: int
    updated_at: str
    rules: tuple[ValidationRuleDef, ...] = ()


# --------------------------------------------------------------------------------------- cleaning
@dataclass(frozen=True, slots=True)
class CleaningRuleDef:
    id: str
    rule_type: str
    targets: tuple[RuleTarget, ...]  # empty = every text column
    params: dict[str, Any]
    enabled: bool
    order: int


@dataclass(frozen=True, slots=True)
class NewCleaningRule:
    rule_type: str
    targets: tuple[RuleTarget, ...]
    params: dict[str, Any]
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class CleaningProfile:
    id: str
    name: str
    description: str | None
    is_default: bool
    version: int
    updated_at: str
    rules: tuple[CleaningRuleDef, ...] = ()


# ------------------------------------------------------------------------------------ runs/results
@dataclass(frozen=True, slots=True)
class RunScope:
    file_ids: tuple[str, ...] = ()
    worksheet_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class QualityRun:
    id: str
    kind: str  # validation | cleaning
    profile_id: str | None
    profile_name: str
    status: RunStatus
    job_id: str | None
    scope: RunScope
    stats: dict[str, Any]
    started_at: str
    finished_at: str | None


@dataclass(frozen=True, slots=True)
class CellLocation:
    file_id: str
    worksheet_id: str
    sheet_name: str
    row: int | None
    col: int | None
    ref: str | None


@dataclass(frozen=True, slots=True)
class NewIssue:
    rule_id: str
    rule_type: str
    severity: str
    file_id: str
    worksheet_id: str
    record_uid: str | None
    row: int | None
    col: int | None
    original: CellValue | None
    key: str
    params: dict[str, Any]
    suggestion: CellValue | None


@dataclass(frozen=True, slots=True)
class Issue:
    id: str
    run_id: str
    rule_id: str
    rule_type: str
    severity: str
    location: CellLocation
    record_uid: str | None
    original: CellValue | None
    key: str
    params: dict[str, Any]
    suggestion: CellValue | None
    status: IssueStatus
    status_reason: str | None
    changed_since_run: bool = False


@dataclass(frozen=True, slots=True)
class IssueFilter:
    severity: str | None = None
    status: str | None = None
    worksheet_id: str | None = None
    rule_id: str | None = None


@dataclass(frozen=True, slots=True)
class IssueCounts:
    by_severity: dict[str, int]
    by_status: dict[str, int]
    by_rule: dict[str, int]


@dataclass(frozen=True, slots=True)
class NewProposal:
    file_id: str
    worksheet_id: str
    record_uid: str
    row: int
    col: int
    original: CellValue
    proposed: CellValue
    applied_rules: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Proposal:
    id: str
    run_id: str
    location: CellLocation
    record_uid: str
    original: CellValue
    proposed: CellValue
    applied_rules: tuple[str, ...]
    status: ProposalStatus
    operation_id: str | None = None


@dataclass(frozen=True, slots=True)
class ProposalFilter:
    status: str | None = None
    rule_type: str | None = None
    worksheet_id: str | None = None
    file_id: str | None = None


@dataclass(frozen=True, slots=True)
class Decisions:
    approve: tuple[str, ...] = ()
    reject: tuple[str, ...] = ()
    reset: tuple[str, ...] = ()  # back to "proposed"
    approve_all: ProposalFilter | None = None
    reject_all: ProposalFilter | None = None


@dataclass(frozen=True, slots=True)
class DecisionResult:
    changed: int
    stale: int
    counts: dict[str, int] = field(default_factory=dict)
