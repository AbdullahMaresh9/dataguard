"""DTOs for matching (API_CONTRACTS.md §9)."""

from __future__ import annotations

from typing import Any, Literal, cast, get_args

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.api.schemas.files import CellValueDto
from app.api.schemas.quality import RunStatusDto
from app.application.use_cases.matching import ColumnSuggestion, TemplateMatch
from app.domain.entities.matching import (
    Candidate,
    GroupAction,
    GroupCounts,
    GroupDetail,
    GroupStatus,
    MatchGroup,
    MatchingProfile,
    MatchingRun,
    MatchingTemplate,
    ProfileInput,
    RecordValues,
    Side,
)
from app.domain.rules.matching import (
    Blocking,
    BlockingKey,
    BlockMethod,
    Comparator,
    ConflictPolicy,
    DuplicateKind,
    FieldRole,
    GroupType,
    MatchClass,
    MatchField,
    MissingPolicy,
    Normalization,
    Thresholds,
    duplicate_kind,
)

ComparatorDto = Literal[
    "exact",
    "normalized_exact",
    "ratio",
    "token_sort",
    "token_set",
    "partial",
    "numeric_tolerance",
    "date_equal",
    "identifier",
]
RoleDto = Literal["primary", "secondary", "excluded"]
MissingDto = Literal["skip", "penalize"]
ConflictDto = Literal["none", "conflict_if_different"]
BlockMethodDto = Literal["exact", "first_token", "last_token", "prefix"]
MatchClassDto = Literal["exact", "high", "medium", "low", "none", "conflicting"]
GroupTypeDto = Literal["pair", "one_to_many", "many_to_one", "many_to_many", "duplicate_cluster"]
GroupStatusDto = Literal["open", "ignored", "kept_both", "resolved"]
DuplicateKindDto = Literal["exact", "by_id", "partial", "fuzzy"]
CohesionDto = Literal["ok", "low_cohesion"]
CandidateStatusDto = Literal["candidate", "confirmed", "rejected"]
GroupActionDto = Literal[
    "ignore", "reopen", "confirm_pair", "reject_pair", "reset_pair", "keep_both", "choose_primary"
]

assert set(get_args(ComparatorDto)) == {c.value for c in Comparator}
assert set(get_args(MatchClassDto)) == {c.value for c in MatchClass}
assert set(get_args(GroupTypeDto)) == {g.value for g in GroupType}
assert set(get_args(GroupActionDto)) == {a.value for a in GroupAction}
assert set(get_args(GroupStatusDto)) == {s.value for s in GroupStatus}
assert set(get_args(DuplicateKindDto)) == {k.value for k in DuplicateKind}


class NormalizationDto(ApiModel):
    arabic: bool = True
    taa_marbuta: bool = False
    casefold: bool = True
    digits: bool = True
    punctuation: bool = False
    leading_zeros: bool = False

    def to_domain(self) -> Normalization:
        return Normalization(
            self.arabic, self.taa_marbuta, self.casefold, self.digits, self.punctuation, self.leading_zeros
        )

    @classmethod
    def of(cls, n: Normalization) -> NormalizationDto:
        return cls(
            arabic=n.arabic,
            taa_marbuta=n.taa_marbuta,
            casefold=n.casefold,
            digits=n.digits,
            punctuation=n.punctuation,
            leading_zeros=n.leading_zeros,
        )


class MatchFieldDto(ApiModel):
    id: str | None = None
    source_col: int = Field(ge=1, le=16_384)
    target_col: int = Field(ge=1, le=16_384)
    role: RoleDto = "secondary"
    comparator: ComparatorDto
    weight: float = Field(default=1.0, ge=0, le=1_000)
    required: bool = False
    field_threshold: float | None = Field(default=None, ge=0, le=100)
    normalization: NormalizationDto = Field(default_factory=NormalizationDto)
    missing_policy: MissingDto | None = None
    conflict_policy: ConflictDto = "none"
    tolerance: float = Field(default=0.0, ge=0, le=1e12)

    def to_domain(self) -> MatchField:
        return MatchField(
            source_col=self.source_col,
            target_col=self.target_col,
            comparator=Comparator(self.comparator),
            weight=self.weight,
            role=FieldRole(self.role),
            required=self.required,
            field_threshold=self.field_threshold,
            normalization=self.normalization.to_domain(),
            missing_policy=MissingPolicy(self.missing_policy) if self.missing_policy else None,
            conflict_policy=ConflictPolicy(self.conflict_policy),
            tolerance=self.tolerance,
        )

    @classmethod
    def of(cls, f: MatchField) -> MatchFieldDto:
        return cls(
            id=f.id or None,
            source_col=f.source_col,
            target_col=f.target_col,
            role=f.role.value,
            comparator=f.comparator.value,
            weight=f.weight,
            required=f.required,
            field_threshold=f.field_threshold,
            normalization=NormalizationDto.of(f.normalization),
            missing_policy=f.missing_policy.value if f.missing_policy else None,
            conflict_policy=f.conflict_policy.value,
            tolerance=f.tolerance,
        )


class ThresholdsDto(ApiModel):
    high: float = Field(default=90.0, ge=0, le=100)
    medium: float = Field(default=75.0, ge=0, le=100)
    low: float = Field(default=60.0, ge=0, le=100)
    min_coverage: float = Field(default=0.6, ge=0, le=1)

    def to_domain(self) -> Thresholds:
        return Thresholds(self.high, self.medium, self.low, self.min_coverage)

    @classmethod
    def of(cls, t: Thresholds) -> ThresholdsDto:
        return cls(high=t.high, medium=t.medium, low=t.low, min_coverage=t.min_coverage)


class BlockingKeyDto(ApiModel):
    source_col: int = Field(ge=1, le=16_384)
    method: BlockMethodDto = "exact"
    length: int = Field(default=3, ge=1, le=20)


class BlockingDto(ApiModel):
    keys: list[BlockingKeyDto] = Field(default_factory=list, max_length=5)
    max_block_size: int = Field(default=2_000, ge=2, le=100_000)
    window: int | None = Field(default=None, ge=2, le=200)

    def to_domain(self) -> Blocking:
        return Blocking(
            tuple(BlockingKey(k.source_col, BlockMethod(k.method), k.length) for k in self.keys),
            self.max_block_size,
            self.window,
        )

    @classmethod
    def of(cls, b: Blocking) -> BlockingDto:
        return cls(
            keys=[
                BlockingKeyDto(source_col=k.source_col, method=k.method.value, length=k.length)
                for k in b.keys
            ],
            max_block_size=b.max_block_size,
            window=b.window,
        )


class MatchingProfileWrite(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    source_worksheet_id: str = Field(min_length=1, max_length=64)
    target_worksheet_id: str | None = Field(default=None, max_length=64)
    rules: list[MatchFieldDto] = Field(min_length=1, max_length=20)
    thresholds: ThresholdsDto = Field(default_factory=ThresholdsDto)
    blocking: BlockingDto = Field(default_factory=BlockingDto)
    missing_value_policy: MissingDto = "skip"
    version: int | None = Field(
        default=None, description="Expected version (optimistic concurrency) on update"
    )

    def to_input(self) -> ProfileInput:
        return ProfileInput(
            name=self.name,
            description=self.description,
            source_worksheet_id=self.source_worksheet_id,
            target_worksheet_id=self.target_worksheet_id,
            fields=tuple(r.to_domain() for r in self.rules),
            thresholds=self.thresholds.to_domain(),
            blocking=self.blocking.to_domain(),
            missing_policy=MissingPolicy(self.missing_value_policy),
        )


class MatchingProfileDto(ApiModel):
    id: str
    name: str
    description: str | None
    purpose: Literal["match", "duplicates", "reconcile"]
    source_worksheet_id: str
    target_worksheet_id: str | None
    rules: list[MatchFieldDto]
    thresholds: ThresholdsDto
    blocking: BlockingDto
    missing_value_policy: MissingDto
    version: int
    updated_at: str

    @classmethod
    def of(cls, p: MatchingProfile) -> MatchingProfileDto:
        return cls(
            id=p.id,
            name=p.name,
            description=p.description,
            purpose=p.purpose,
            source_worksheet_id=p.source_worksheet_id,
            target_worksheet_id=p.target_worksheet_id,
            rules=[MatchFieldDto.of(f) for f in p.fields],
            thresholds=ThresholdsDto.of(p.thresholds),
            blocking=BlockingDto.of(p.blocking),
            missing_value_policy=p.missing_policy.value,
            version=p.version,
            updated_at=p.updated_at,
        )


class MatchingProfileListDto(ApiModel):
    items: list[MatchingProfileDto]


class SuggestRequest(ApiModel):
    source_worksheet_id: str = Field(min_length=1, max_length=64)
    target_worksheet_id: str = Field(min_length=1, max_length=64)


class ReasonDto(ApiModel):
    key: str
    params: dict[str, Any] = Field(default_factory=dict)


class ColumnSuggestionDto(ApiModel):
    source_col: int
    target_col: int
    score: float
    comparator: ComparatorDto
    role: RoleDto
    conflict_policy: ConflictDto
    reasons: list[ReasonDto]

    @classmethod
    def of(cls, s: ColumnSuggestion) -> ColumnSuggestionDto:
        return cls(
            source_col=s.source_col,
            target_col=s.target_col,
            score=s.score,
            comparator=s.comparator.value,
            role=s.role.value,
            conflict_policy=s.conflict_policy.value,
            reasons=[ReasonDto(key=str(r["key"]), params=dict(r.get("params", {}))) for r in s.reasons],
        )


class ColumnSuggestionListDto(ApiModel):
    items: list[ColumnSuggestionDto]


class MatchingRunRequest(ApiModel):
    profile_id: str = Field(min_length=1, max_length=64)


class MatchingRunDto(ApiModel):
    id: str
    profile_id: str | None
    profile_name: str
    status: RunStatusDto
    job_id: str | None
    source_worksheet_id: str
    target_worksheet_id: str | None
    stats: dict[str, Any]
    started_at: str
    finished_at: str | None
    stale: bool = False
    stale_reasons: list[Literal["edited", "structure"]] = Field(default_factory=list)

    @classmethod
    def of(cls, r: MatchingRun) -> MatchingRunDto:
        return cls(
            id=r.id,
            profile_id=r.profile_id,
            profile_name=r.profile_name,
            status=r.status.value,
            job_id=r.job_id,
            source_worksheet_id=r.source_worksheet_id,
            target_worksheet_id=r.target_worksheet_id,
            stats=r.stats,
            started_at=r.started_at,
            finished_at=r.finished_at,
            stale=r.stale,
            stale_reasons=list(r.stale_reasons),
        )


class MatchingRunListDto(ApiModel):
    items: list[MatchingRunDto]


class FieldReasonDto(ApiModel):
    source_col: int
    target_col: int
    comparator: str
    present: bool
    similarity: float | None
    raw_similarity: float | None
    weight: float
    contribution: float
    reason_key: str
    left: str
    right: str


class SideDto(ApiModel):
    file_id: str
    worksheet_id: str
    sheet: str
    row: int
    ref: str

    @classmethod
    def of(cls, s: Side) -> SideDto:
        return cls(file_id=s.file_id, worksheet_id=s.worksheet_id, sheet=s.sheet, row=s.row, ref=s.ref)


class CandidateDto(ApiModel):
    id: str
    group_id: str
    left: SideDto
    right: SideDto
    score: float
    coverage: float
    classification: MatchClassDto
    reasons: list[FieldReasonDto]
    flags: list[str]
    status: CandidateStatusDto
    duplicate_kind: DuplicateKindDto

    @classmethod
    def of(cls, c: Candidate) -> CandidateDto:
        return cls(
            id=c.id,
            group_id=c.group_id,
            left=SideDto.of(c.left),
            right=SideDto.of(c.right),
            score=c.score,
            coverage=c.coverage,
            classification=c.classification.value,
            reasons=[FieldReasonDto.model_validate(r) for r in c.reasons],
            flags=list(c.flags),
            status=c.status.value,
            duplicate_kind=duplicate_kind(c.classification, c.score, c.reasons).value,
        )


class MatchGroupDto(ApiModel):
    id: str
    run_id: str
    group_type: GroupTypeDto
    classification: MatchClassDto
    max_score: float
    min_pair_score: float
    left_count: int
    right_count: int
    candidate_count: int
    status: GroupStatusDto
    best: CandidateDto | None
    cohesion: CohesionDto | None
    primary_record_uid: str | None
    status_reason: str | None
    decision_op_id: str | None

    @classmethod
    def of(cls, g: MatchGroup) -> MatchGroupDto:
        return cls(
            id=g.id,
            run_id=g.run_id,
            group_type=g.group_type.value,
            classification=g.classification.value,
            max_score=g.max_score,
            min_pair_score=g.min_pair_score,
            left_count=g.left_count,
            right_count=g.right_count,
            candidate_count=g.candidate_count,
            status=g.status.value,
            best=CandidateDto.of(g.best) if g.best else None,
            cohesion=cast("CohesionDto | None", g.cohesion),
            primary_record_uid=g.primary_record_uid,
            status_reason=g.status_reason,
            decision_op_id=g.decision_op_id,
        )


class MatchGroupPage(ApiModel):
    items: list[MatchGroupDto]
    next_cursor: str | None


class GroupCountsDto(ApiModel):
    by_classification: dict[str, int]
    by_group_type: dict[str, int]
    by_status: dict[str, int]
    candidates_by_status: dict[str, int]

    @classmethod
    def of(cls, c: GroupCounts) -> GroupCountsDto:
        return cls(
            by_classification=c.by_classification,
            by_group_type=c.by_group_type,
            by_status=c.by_status,
            candidates_by_status=c.candidates_by_status,
        )


class RecordValuesDto(ApiModel):
    record_uid: str
    worksheet_id: str
    row: int
    values: list[CellValueDto]

    @classmethod
    def of(cls, r: RecordValues) -> RecordValuesDto:
        return cls(
            record_uid=r.uid,
            worksheet_id=r.worksheet_id,
            row=r.row,
            values=[CellValueDto.of(v) for v in r.values],
        )


class GroupFieldDto(ApiModel):
    left_col: int  # column in the run's source sheet
    right_col: int  # column in the target sheet (the same sheet when looking for duplicates)
    header: str | None


class GroupDetailDto(ApiModel):
    group: MatchGroupDto
    candidates: list[CandidateDto]
    records: list[RecordValuesDto]
    fields: list[GroupFieldDto]
    changed_records: list[str] = Field(default_factory=list)

    @classmethod
    def of(cls, d: GroupDetail) -> GroupDetailDto:
        return cls(
            group=MatchGroupDto.of(d.group),
            candidates=[CandidateDto.of(c) for c in d.candidates],
            records=[RecordValuesDto.of(r) for r in d.records],
            fields=[
                GroupFieldDto(left_col=f.left_col, right_col=f.right_col, header=f.header) for f in d.fields
            ],
            changed_records=list(d.changed_records),
        )


class GroupDecisionRequest(ApiModel):
    action: GroupActionDto
    candidate_id: str | None = Field(default=None, max_length=64)
    record_uid: str | None = Field(default=None, max_length=64)
    reason: str | None = Field(default=None, max_length=500)


class TemplateFieldDto(ApiModel):
    source_header: str
    target_header: str


class MatchingTemplateDto(ApiModel):
    id: str
    name: str
    purpose: str
    fields: list[TemplateFieldDto]
    use_count: int
    updated_at: str

    @classmethod
    def of(cls, t: MatchingTemplate) -> MatchingTemplateDto:
        return cls(
            id=t.id,
            name=t.name,
            purpose=t.purpose,
            fields=[
                TemplateFieldDto(source_header=f.source_header, target_header=f.target_header)
                for f in t.fields
            ],
            use_count=t.use_count,
            updated_at=t.updated_at,
        )


class MatchingTemplateListDto(ApiModel):
    items: list[MatchingTemplateDto]


class ApplyTemplateRequest(ApiModel):
    source_worksheet_id: str = Field(min_length=1, max_length=64)
    target_worksheet_id: str | None = Field(default=None, max_length=64)
    template_id: str | None = Field(default=None, max_length=64)


class TemplateMatchDto(ApiModel):
    template: MatchingTemplateDto
    rules: list[MatchFieldDto]
    missing: list[str]
    coverage: float
    thresholds: ThresholdsDto
    blocking: BlockingDto
    missing_value_policy: MissingDto

    @classmethod
    def of(cls, m: TemplateMatch) -> TemplateMatchDto:
        return cls(
            template=MatchingTemplateDto.of(m.template),
            rules=[MatchFieldDto.of(f) for f in m.fields],
            missing=list(m.missing),
            coverage=m.coverage,
            thresholds=ThresholdsDto.of(m.thresholds),
            blocking=BlockingDto.of(m.blocking),
            missing_value_policy=m.missing_policy.value,
        )
