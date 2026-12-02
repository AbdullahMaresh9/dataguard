"""DTOs for exports and the export-folder setting (API_CONTRACTS.md §12)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.domain.entities.export import ExportFolder, ExportJob

ExportFormatDto = Literal["xlsx", "xlsm", "csv"]
ExportTargetMode = Literal["download", "export_folder"]
ExportStatusDto = Literal["queued", "running", "verifying", "completed", "failed", "cancelled"]


class ExportTargetDto(ApiModel):
    mode: ExportTargetMode


class CreateExportRequest(ApiModel):
    file_id: str = Field(max_length=64)
    format: ExportFormatDto
    target: ExportTargetDto
    file_name: str | None = Field(default=None, max_length=200)
    overwrite: bool = False


class ExportAccepted(ApiModel):
    export_id: str
    job_id: str


class ExportDto(ApiModel):
    id: str
    file_id: str
    export_type: Literal["corrected_workbook", "xls_converted"]
    format: ExportFormatDto
    source_version_no: int
    target: ExportTargetMode
    file_name: str
    status: ExportStatusDto
    target_path: str | None
    downloadable: bool
    sha256: str | None
    size_bytes: int | None
    overwritten: bool
    verification: dict[str, Any] | None
    error: dict[str, Any] | None
    job_id: str | None
    created_at: str
    finished_at: str | None

    @classmethod
    def of(cls, e: ExportJob) -> ExportDto:
        return cls(
            id=e.id,
            file_id=e.file_id,
            export_type=e.export_type.value,
            format=e.format.value,
            source_version_no=e.source_version_no,
            target=e.target.value,
            file_name=e.file_name,
            status=e.status.value,
            target_path=e.target_path,
            downloadable=e.downloadable,
            sha256=e.sha256,
            size_bytes=e.size_bytes,
            overwritten=e.overwritten,
            verification=e.verification,
            error=e.error,
            job_id=e.job_id,
            created_at=e.created_at,
            finished_at=e.finished_at,
        )


class ExportList(ApiModel):
    items: list[ExportDto]


class ExportFolderDto(ApiModel):
    path: str
    is_default: bool

    @classmethod
    def of(cls, f: ExportFolder) -> ExportFolderDto:
        return cls(path=f.path, is_default=f.is_default)


class UpdateExportFolderRequest(ApiModel):
    path: str | None = Field(default=None, max_length=1000)
