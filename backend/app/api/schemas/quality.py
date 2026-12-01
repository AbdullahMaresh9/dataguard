"""DTOs for canonical fields, validation and cleaning (API_CONTRACTS.md §7, §8, §9 column-mappings)."""

from __future__ import annotations

from typing import Any, Literal, get_args

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.api.schemas.files import CellValueDto, OperationDto
from app.application.use_cases.cleaning import ApplyResult, CleaningRuleInput, PreviewResult
from app.application.use_cases.validation import RuleInput
from app.domain.entities.quality import (
    CanonicalField,
    CellLocation,
    CleaningProfile,
    CleaningRuleDef,
    ColumnMapping,
    ColumnRef,
    DecisionResult,
    Decisions,
    Issue,
    IssueCounts,
    Proposal,
    ProposalFilter,
    QualityRun,
    RuleTarget,
    RunScope,
    ValidationProfile,
    ValidationRuleDef,
)
from app.domain.rules.cleaning import CleaningRuleType
from app.domain.rules.validation import ValidationRuleType

Severity = Literal["critical", "warning", "info"]
SemanticTypeDto = Literal["identifier", "name", "phone", "email", "date", "number", "text", "category"]
ValidationRuleTypeDto = Literal[
    "required",
    "empty_cell",
    "text_length",
    "word_count",
    "name_completeness",
    "numeric_range",
    "date_valid",
    "email",
    "phone",
    "unique",
    "allowed_values",
    "regex",
    "custom_column",
    "cross_field",
    "numeric_precision",
    "invisible_chars",
]
CleaningRuleTypeDto = Literal[
    "trim",
    "collapse_spaces",
    "nbsp",
    "invisible_chars",
    "bidi_marks",
    "alef_normalize",
    "alef_maqsura",
    "taa_marbuta",
    "hamza_carriers",
    "tatweel",
    "diacritics",
    "arabic_digits",
    "persian_letters",
    "presentation_forms",
    "numeric_text",
    "date_format",
    "custom_regex_replace",
]
RunStatusDto = Literal["queued", "running", "completed", "failed", "cancelled", "superseded"]
ProposalStatusDto = Literal["proposed", "approved", "rejected", "applied", "reverted", "stale"]
IssueStatusDto = Literal["open", "resolved", "ignored", "superseded"]

assert set(get_args(ValidationRuleTypeDto)) == {t.value for t in ValidationRuleType}
assert set(get_args(CleaningRuleTypeDto)) == {t.value for t in CleaningRuleType}


# ------------------------------------------------------------------ shared
class TargetDto(ApiModel):
    """A canonical field, or one column (``worksheetId`` + 1-based ``col``)."""

    canonical_field_id: str | None = Field(default=None, max_length=64)
    worksheet_id: str | None = Field(default=None, max_length=64)
    col: int | None = Field(default=None, ge=1, le=16_384)

    @classmethod
    def of(cls, t: RuleTarget) -> TargetDto:
        return cls(
            canonical_field_id=t.field_id,
            worksheet_id=t.column.worksheet_id if t.column else None,
            col=t.column.col if t.column else None,
        )

    def to_domain(self) -> RuleTarget:
        column = ColumnRef(self.worksheet_id, self.col) if self.worksheet_id and self.col else None
        return RuleTarget(self.canonical_field_id, column)


class CellLocationDto(ApiModel):
    file_id: str
    worksheet_id: str
    sheet: str
    row: int | None
    col: int | None
    ref: str | None

    @classmethod
    def of(cls, loc: CellLocation) -> CellLocationDto:
        return cls(
            file_id=loc.file_id,
            worksheet_id=loc.worksheet_id,
            sheet=loc.sheet_name,
            row=loc.row,
            col=loc.col,
            ref=loc.ref,
        )


class ScopeDto(ApiModel):
    file_ids: list[str] = Field(default_factory=list, max_length=200)
    worksheet_ids: list[str] = Field(default_factory=list, max_length=1000)

    def to_domain(self) -> RunScope:
        return RunScope(tuple(self.file_ids), tuple(self.worksheet_ids))


class RunRequest(ApiModel):
    profile_id: str = Field(min_length=1, max_length=64)
    scope: ScopeDto = Field(default_factory=ScopeDto)


class RunAccepted(ApiModel):
    run_id: str
    job_id: str


class RunDto(ApiModel):
    id: str
    kind: Literal["validation", "cleaning"]
    profile_id: str | None
    profile_name: str
    status: RunStatusDto
    job_id: str | None
    scope: ScopeDto
    stats: dict[str, Any]
    started_at: str
    finished_at: str | None

    @classmethod
    def of(cls, r: QualityRun) -> RunDto:
        return cls(
            id=r.id,
            kind=r.kind,
            profile_id=r.profile_id,
            profile_name=r.profile_name,
            status=r.status.value,
            job_id=r.job_id,
            scope=ScopeDto(file_ids=list(r.scope.file_ids), worksheet_ids=list(r.scope.worksheet_ids)),
            stats=r.stats,
            started_at=r.started_at,
            finished_at=r.finished_at,
        )


class RunListDto(ApiModel):
    items: list[RunDto]


class ProfileWrite(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    is_default: bool = False


class DeletedDto(ApiModel):
    deleted: bool
    archived: bool


# ------------------------------------------------------------------ canonical fields
class FieldDto(ApiModel):
    id: str
    key: str
    label_ar: str
    label_en: str | None
    semantic_type: SemanticTypeDto

    @classmethod
    def of(cls, f: CanonicalField) -> FieldDto:
        return cls(
            id=f.id, key=f.key, label_ar=f.label_ar, label_en=f.label_en, semantic_type=f.semantic_type.value
        )


class FieldListDto(ApiModel):
    items: list[FieldDto]


class FieldCreate(ApiModel):
    key: str = Field(min_length=1, max_length=64)
    label_ar: str = Field(min_length=1, max_length=120)
    label_en: str | None = Field(default=None, max_length=120)
    semantic_type: SemanticTypeDto


class MappingDto(ApiModel):
    worksheet_id: str
    col: int
    canonical_field_id: str
    field_key: str

    @classmethod
    def of(cls, m: ColumnMapping) -> MappingDto:
        return cls(
            worksheet_id=m.worksheet_id, col=m.col, canonical_field_id=m.field_id, field_key=m.field_key
        )


class MappingListDto(ApiModel):
    items: list[MappingDto]


class MappingItem(ApiModel):
    col: int = Field(ge=1, le=16_384)
    canonical_field_id: str = Field(min_length=1, max_length=64)
    method: Literal["manual", "suggested_accepted"] = "manual"


class MappingsPut(ApiModel):
    worksheet_id: str = Field(min_length=1, max_length=64)
    mappings: list[MappingItem] = Field(max_length=500)


# ------------------------------------------------------------------ validation
class ValidationRuleWrite(ApiModel):
    rule_type: ValidationRuleTypeDto
    scope: Literal["file", "sheet", "column", "row", "cell"]
    target: TargetDto = Field(default_factory=TargetDto)
    params: dict[str, Any] = Field(default_factory=dict)
    severity: Severity = "warning"
    enabled: bool = True

    def to_input(self) -> RuleInput:
        return RuleInput(
            self.rule_type,
            self.scope,
            self.target.to_domain(),
            dict(self.params),
            self.severity,
            self.enabled,
        )


class ValidationRuleDto(ApiModel):
    id: str
    rule_type: ValidationRuleTypeDto
    scope: Literal["file", "sheet", "column", "row", "cell"]
    target: TargetDto
    params: dict[str, Any]
    severity: Severity
    enabled: bool
    order: int

    @classmethod
    def of(cls, r: ValidationRuleDef) -> ValidationRuleDto:
        return cls(
            id=r.id,
            rule_type=r.rule_type,
            scope=r.scope,
            target=TargetDto.of(r.target),
            params=r.params,
            severity=r.severity,
            enabled=r.enabled,
            order=r.order,
        )


class ValidationProfileDto(ApiModel):
    id: str
    name: str
    description: str | None
    is_default: bool
    version: int
    updated_at: str
    rules: list[ValidationRuleDto]

    @classmethod
    def of(cls, p: ValidationProfile) -> ValidationProfileDto:
        return cls(
            id=p.id,
            name=p.name,
            description=p.description,
            is_default=p.is_default,
            version=p.version,
            updated_at=p.updated_at,
            rules=[ValidationRuleDto.of(r) for r in p.rules],
        )


class ValidationProfileListDto(ApiModel):
    items: list[ValidationProfileDto]


class ValidationProfileCreate(ProfileWrite):
    rules: list[ValidationRuleWrite] = Field(default_factory=list, max_length=200)


class IssueDto(ApiModel):
    id: str
    run_id: str
    rule_id: str
    rule_type: str
    severity: Severity
    location: CellLocationDto
    record_uid: str | None
    original_value: CellValueDto | None
    explanation_key: str
    explanation_params: dict[str, Any]
    suggested_value: CellValueDto | None
    status: IssueStatusDto
    status_reason: str | None
    changed_since_run: bool

    @classmethod
    def of(cls, i: Issue) -> IssueDto:
        return cls(
            id=i.id,
            run_id=i.run_id,
            rule_id=i.rule_id,
            rule_type=i.rule_type,
            severity=i.severity,
            location=CellLocationDto.of(i.location),
            record_uid=i.record_uid,
            original_value=CellValueDto.of(i.original) if i.original is not None else None,
            explanation_key=i.key,
            explanation_params=i.params,
            suggested_value=CellValueDto.of(i.suggestion) if i.suggestion is not None else None,
            status=i.status.value,
            status_reason=i.status_reason,
            changed_since_run=i.changed_since_run,
        )


class IssuePage(ApiModel):
    items: list[IssueDto]
    next_cursor: str | None


class IssueCountsDto(ApiModel):
    by_severity: dict[str, int]
    by_status: dict[str, int]
    by_rule: dict[str, int]

    @classmethod
    def of(cls, c: IssueCounts) -> IssueCountsDto:
        return cls(by_severity=c.by_severity, by_status=c.by_status, by_rule=c.by_rule)


class IssuePatch(ApiModel):
    status: Literal["ignored", "open"]
    reason: str | None = Field(default=None, max_length=1000)


class ApplySuggestionRequest(ApiModel):
    acknowledged_risks: list[str] = Field(default_factory=list, max_length=50)


# ------------------------------------------------------------------ cleaning
class CleaningRuleWrite(ApiModel):
    rule_type: CleaningRuleTypeDto
    targets: list[TargetDto] = Field(default_factory=list, max_length=200)
    params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True

    def to_input(self) -> CleaningRuleInput:
        return CleaningRuleInput(
            self.rule_type, tuple(t.to_domain() for t in self.targets), dict(self.params), self.enabled
        )


class CleaningRuleDto(ApiModel):
    id: str
    rule_type: CleaningRuleTypeDto
    targets: list[TargetDto]
    params: dict[str, Any]
    enabled: bool
    order: int

    @classmethod
    def of(cls, r: CleaningRuleDef) -> CleaningRuleDto:
        return cls(
            id=r.id,
            rule_type=r.rule_type,
            targets=[TargetDto.of(t) for t in r.targets],
            params=r.params,
            enabled=r.enabled,
            order=r.order,
        )


class CleaningProfileDto(ApiModel):
    id: str
    name: str
    description: str | None
    is_default: bool
    version: int
    updated_at: str
    rules: list[CleaningRuleDto]

    @classmethod
    def of(cls, p: CleaningProfile) -> CleaningProfileDto:
        return cls(
            id=p.id,
            name=p.name,
            description=p.description,
            is_default=p.is_default,
            version=p.version,
            updated_at=p.updated_at,
            rules=[CleaningRuleDto.of(r) for r in p.rules],
        )


class CleaningProfileListDto(ApiModel):
    items: list[CleaningProfileDto]


class CleaningProfileWrite(ProfileWrite):
    rules: list[CleaningRuleWrite] | None = Field(default=None, max_length=100)


class PreviewRequest(ApiModel):
    value: CellValueDto
    rules: list[CleaningRuleWrite] = Field(max_length=100)


class InvisibleCharDto(ApiModel):
    codepoint: str
    name: str
    index: int


class AppliedRuleDto(ApiModel):
    rule_type: CleaningRuleTypeDto
    description_key: str

    @classmethod
    def of(cls, rule_type: str) -> AppliedRuleDto:
        return cls(rule_type=rule_type, description_key=f"cleaning.rule.{rule_type}")


class PreviewDto(ApiModel):
    changed: bool
    proposed: CellValueDto | None
    applied_rules: list[AppliedRuleDto]
    invisible_chars: list[InvisibleCharDto]

    @classmethod
    def of(cls, p: PreviewResult) -> PreviewDto:
        return cls(
            changed=p.proposed is not None,
            proposed=CellValueDto.of(p.proposed) if p.proposed is not None else None,
            applied_rules=[AppliedRuleDto.of(r) for r in p.applied],
            invisible_chars=[InvisibleCharDto(**c) for c in p.invisible],
        )


class ProposalDto(ApiModel):
    id: str
    run_id: str
    location: CellLocationDto
    record_uid: str
    original_value: CellValueDto
    proposed_value: CellValueDto
    applied_rules: list[AppliedRuleDto]
    invisible_chars: list[InvisibleCharDto]
    status: ProposalStatusDto
    operation_id: str | None

    @classmethod
    def of(cls, p: Proposal, invisible: list[dict[str, Any]]) -> ProposalDto:
        return cls(
            id=p.id,
            run_id=p.run_id,
            location=CellLocationDto.of(p.location),
            record_uid=p.record_uid,
            original_value=CellValueDto.of(p.original),
            proposed_value=CellValueDto.of(p.proposed),
            applied_rules=[AppliedRuleDto.of(r) for r in p.applied_rules],
            invisible_chars=[InvisibleCharDto(**c) for c in invisible],
            status=p.status.value,
            operation_id=p.operation_id,
        )


class ProposalPage(ApiModel):
    items: list[ProposalDto]
    next_cursor: str | None


class ProposalCountsDto(ApiModel):
    by_status: dict[str, int]
    by_rule: dict[str, int]


class ProposalFilterDto(ApiModel):
    status: Literal["proposed", "approved", "rejected"] | None = None
    rule_type: CleaningRuleTypeDto | None = None
    worksheet_id: str | None = Field(default=None, max_length=64)
    file_id: str | None = Field(default=None, max_length=64)

    def to_domain(self) -> ProposalFilter:
        return ProposalFilter(self.status, self.rule_type, self.worksheet_id, self.file_id)


class DecisionsRequest(ApiModel):
    approve: list[str] = Field(default_factory=list, max_length=10_000)
    reject: list[str] = Field(default_factory=list, max_length=10_000)
    reset: list[str] = Field(default_factory=list, max_length=10_000)
    approve_all: ProposalFilterDto | None = None
    reject_all: ProposalFilterDto | None = None

    def to_domain(self) -> Decisions:
        return Decisions(
            approve=tuple(self.approve),
            reject=tuple(self.reject),
            reset=tuple(self.reset),
            approve_all=self.approve_all.to_domain() if self.approve_all else None,
            reject_all=self.reject_all.to_domain() if self.reject_all else None,
        )


class DecisionsDto(ApiModel):
    changed: int
    stale: int
    counts: dict[str, int]

    @classmethod
    def of(cls, d: DecisionResult) -> DecisionsDto:
        return cls(changed=d.changed, stale=d.stale, counts=d.counts)


class ApplyRequest(ApiModel):
    proposal_ids: list[str] | None = Field(default=None, min_length=1, max_length=10_000)
    file_id: str | None = Field(default=None, max_length=64)
    acknowledged_risks: list[str] = Field(default_factory=list, max_length=50)


class ApplyDto(ApiModel):
    operation: OperationDto
    applied: int
    remaining: int

    @classmethod
    def of(cls, r: ApplyResult) -> ApplyDto:
        return cls(operation=OperationDto.of(r.operation), applied=r.applied, remaining=r.remaining)
