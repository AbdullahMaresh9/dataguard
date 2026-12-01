"""Phase 7 operation requests (API_CONTRACTS.md §10): merge, reconcile and group decisions."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.api.schemas.files import CellValueDto, OperationDto, OperationRequest
from app.application.use_cases.operations import MergeRequest, ReconcileEntry, ReconcileRequest
from app.domain.rules.reconcile import FieldSource, SourceKind

_ID = Field(min_length=1, max_length=64)
_REASON = Field(default=None, max_length=1000)


class MergeFieldSourceDto(ApiModel):
    """Where the value of one field of the primary record comes from. ``col`` is the primary
    record's column; ``secondaryCol`` overrides the mapped column of the secondary record."""

    col: int = Field(ge=1, le=16_384)
    source: Literal["primary", "secondary", "custom"]
    secondary_col: int | None = Field(default=None, ge=1, le=16_384)
    value: CellValueDto | None = None

    def to_domain(self) -> FieldSource:
        return FieldSource(
            self.col,
            SourceKind(self.source),
            self.secondary_col,
            self.value.to_domain() if self.value is not None else None,
        )


class MergeOperationRequest(ApiModel):
    type: Literal["merge_fields"]
    workspace_id: str = _ID
    primary_record_uid: str = _ID
    secondary_record_uid: str = _ID
    field_sources: list[MergeFieldSourceDto] = Field(max_length=512)
    match_group_id: str | None = Field(default=None, max_length=64)
    reason: str | None = _REASON

    def to_domain(self) -> MergeRequest:
        return MergeRequest(
            self.primary_record_uid,
            self.secondary_record_uid,
            tuple(f.to_domain() for f in self.field_sources),
            self.match_group_id,
            self.reason,
        )


class ReconcileFieldDto(ApiModel):
    """One field of the corrected record: ``reference`` copies the reference record's value,
    ``keep`` leaves it (same as omitting it), ``custom`` writes ``value``."""

    col: int = Field(ge=1, le=16_384)
    source: Literal["reference", "keep", "custom"]
    reference_col: int | None = Field(default=None, ge=1, le=16_384)
    value: CellValueDto | None = None

    def to_domain(self) -> FieldSource:
        kind = {"reference": SourceKind.SECONDARY, "keep": SourceKind.PRIMARY, "custom": SourceKind.CUSTOM}
        return FieldSource(
            self.col,
            kind[self.source],
            self.reference_col,
            self.value.to_domain() if self.value is not None else None,
        )


class ReconcileEntryDto(ApiModel):
    item_id: str = _ID
    reference_side: Literal["left", "right"]
    fields: list[ReconcileFieldDto] = Field(max_length=512)


class ReconcileOperationRequest(ApiModel):
    type: Literal["reconcile_apply"]
    workspace_id: str = _ID
    entries: list[ReconcileEntryDto] = Field(min_length=1, max_length=500)
    reason: str | None = _REASON

    def to_domain(self) -> ReconcileRequest:
        return ReconcileRequest(
            tuple(
                ReconcileEntry(e.item_id, e.reference_side, tuple(f.to_domain() for f in e.fields))
                for e in self.entries
            ),
            self.reason,
        )


class GroupDecisionOperationRequest(ApiModel):
    """DB-only decisions: no cell changes (SCOPE §4)."""

    type: Literal["keep_both", "mark_ignored"]
    workspace_id: str = _ID
    match_group_id: str = _ID
    reason: str | None = _REASON


class ChoosePrimaryOperationRequest(ApiModel):
    type: Literal["choose_primary"]
    workspace_id: str = _ID
    match_group_id: str = _ID
    record_uid: str = _ID
    reason: str | None = _REASON


AnyOperationRequest = Annotated[
    OperationRequest
    | MergeOperationRequest
    | ReconcileOperationRequest
    | GroupDecisionOperationRequest
    | ChoosePrimaryOperationRequest,
    Field(discriminator="type"),
]


class ApproveRequest(ApiModel):
    confirmation_token: str = Field(min_length=1, max_length=200)


class RejectRequest(ApiModel):
    reason: str | None = _REASON


class OperationPage(ApiModel):
    items: list[OperationDto]
    next_cursor: str | None
