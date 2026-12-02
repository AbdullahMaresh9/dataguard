"""DTOs for workspaces, jobs and the audit log (API_CONTRACTS.md §3, §5, §12)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.domain.entities.audit import AuditChainVerification, AuditEntry
from app.domain.entities.job import Job
from app.domain.entities.workspace import RecoveryReport, Workspace

WorkspaceStatusDto = Literal["active", "archived", "missing"]
JobStatusDto = Literal["queued", "running", "succeeded", "failed", "cancelling", "cancelled", "interrupted"]


class WorkspaceDto(ApiModel):
    id: str
    name: str
    status: WorkspaceStatusDto
    revision: int | None = Field(
        description="Workspace revision for If-Match; null when the workspace is missing"
    )
    schema_revision: str | None
    created_at: datetime
    last_opened_at: datetime | None

    @classmethod
    def of(cls, ws: Workspace) -> WorkspaceDto:
        return cls(
            id=ws.id,
            name=ws.name,
            status=ws.status.value,
            revision=ws.revision,
            schema_revision=ws.schema_revision,
            created_at=ws.created_at,
            last_opened_at=ws.last_opened_at,
        )


class WorkspacePage(ApiModel):
    items: list[WorkspaceDto]
    next_cursor: str | None = None


class CreateWorkspaceRequest(ApiModel):
    name: str = Field(min_length=1, max_length=400)


class UpdateWorkspaceRequest(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=400)
    archived: bool | None = None


class RecoveryReportDto(ApiModel):
    migrated_from: str | None
    migrated_to: str
    interrupted_jobs: list[str]
    quick_check_ok: bool
    aborted_saves: list[str]
    interrupted_imports: list[str]

    @classmethod
    def of(cls, r: RecoveryReport) -> RecoveryReportDto:
        return cls(
            migrated_from=r.migrated_from,
            migrated_to=r.migrated_to,
            interrupted_jobs=list(r.interrupted_jobs),
            quick_check_ok=r.quick_check_ok,
            aborted_saves=list(r.aborted_saves),
            interrupted_imports=list(r.interrupted_imports),
        )


class OpenWorkspaceResponse(ApiModel):
    workspace: WorkspaceDto
    recovery: RecoveryReportDto


class JobDto(ApiModel):
    id: str
    workspace_id: str
    kind: str
    status: JobStatusDto
    progress: float = Field(ge=0, le=1)
    stage_key: str | None
    cancellable: bool
    result: dict[str, Any] | None
    error: dict[str, Any] | None
    created_at: str
    started_at: str | None
    finished_at: str | None

    @classmethod
    def of(cls, j: Job) -> JobDto:
        return cls(
            id=j.id,
            workspace_id=j.workspace_id,
            kind=j.kind,
            status=j.status.value,
            progress=j.progress,
            stage_key=j.stage_key,
            cancellable=j.cancellable,
            result=j.result,
            error=j.error,
            created_at=j.created_at,
            started_at=j.started_at,
            finished_at=j.finished_at,
        )


class JobAccepted(ApiModel):
    job_id: str


class TextValue(ApiModel):
    """``CellValue`` of kind text (API_CONTRACTS §3). P2 audit events only carry text values."""

    t: Literal["s"] = "s"
    raw: str


class AuditEntryDto(ApiModel):
    id: str
    seq: int
    at: str
    event_type: str
    actor: str
    operation_id: str | None
    file_id: str | None
    sheet_name: str | None
    location: str | None
    old_value: TextValue | None
    new_value: TextValue | None
    reason: str | None
    approval_status: str | None
    result: Literal["success", "failure"]
    rollback_status: Literal["none", "reverted", "rolled_back"]
    detail: dict[str, str | int | float | bool | None] | None = None

    @classmethod
    def of(cls, e: AuditEntry) -> AuditEntryDto:
        ev = e.event
        return cls(
            id=e.id,
            seq=e.seq,
            at=e.at,
            event_type=ev.event_type,
            actor=ev.actor,
            operation_id=ev.operation_id,
            file_id=ev.source_file_id,
            sheet_name=ev.worksheet_name,
            location=ev.location,
            old_value=None if ev.old_value is None else TextValue(raw=ev.old_value),
            new_value=None if ev.new_value is None else TextValue(raw=ev.new_value),
            reason=ev.reason,
            approval_status=ev.approval_status,
            result=ev.result.value,
            rollback_status=ev.rollback_status.value,
            detail=_flat(ev.detail),
        )


def _flat(detail: Any) -> dict[str, str | int | float | bool | None] | None:
    """Scalar detail fields only (nested values are internal diagnostics)."""
    if not isinstance(detail, dict):
        return None
    return {str(k): v for k, v in detail.items() if v is None or isinstance(v, str | int | float | bool)}


class AuditEventTypes(ApiModel):
    items: list[str]


class AuditPage(ApiModel):
    items: list[AuditEntryDto]
    next_cursor: str | None = None


class AuditVerifyRequest(ApiModel):
    workspace_id: str


class AuditVerifyResponse(ApiModel):
    valid: bool
    checked: int
    first_broken_seq: int | None

    @classmethod
    def of(cls, v: AuditChainVerification) -> AuditVerifyResponse:
        return cls(valid=v.valid, checked=v.checked, first_broken_seq=v.first_broken_seq)


class LauncherOtpResponse(ApiModel):
    otp: str
