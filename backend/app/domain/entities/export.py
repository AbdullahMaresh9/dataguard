"""Export of a corrected file (SRS FR-12, API_CONTRACTS.md §12, DATABASE.md §4.7)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ExportType(StrEnum):
    CORRECTED_WORKBOOK = "corrected_workbook"  # byte copy of the current saved version
    XLS_CONVERTED = "xls_converted"  # legacy XLS → XLSX, values only (EXCEL_PRESERVATION §7.4)


class ExportFormat(StrEnum):
    XLSX = "xlsx"
    XLSM = "xlsm"
    CSV = "csv"


class ExportTarget(StrEnum):
    DOWNLOAD = "download"
    EXPORT_FOLDER = "export_folder"


class ExportStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class ExportSource:
    """The saved version an export copies (resolved when the export is requested)."""

    file_id: str
    display_name: str
    format: str
    version_id: str
    version_no: int
    relpath: str
    sha256: str
    manifest_relpath: str | None


@dataclass(frozen=True, slots=True)
class ExportJob:
    id: str
    file_id: str
    export_type: ExportType
    format: ExportFormat
    source_version_id: str | None
    source_version_no: int
    target: ExportTarget
    file_name: str
    status: ExportStatus
    created_at: str
    target_path: str | None = None
    stored_relpath: str | None = None
    temp_relpath: str | None = None
    verification: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    job_id: str | None = None
    finished_at: str | None = None
    purged_at: str | None = None
    overwritten: bool = False

    @property
    def downloadable(self) -> bool:
        return (
            self.status is ExportStatus.COMPLETED
            and self.target is ExportTarget.DOWNLOAD
            and self.stored_relpath is not None
            and self.purged_at is None
        )


@dataclass(frozen=True, slots=True)
class ExportArtifact:
    """A verified file in staging, ready to be published."""

    sha256: str
    size: int
    verification: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ExportFolder:
    path: str
    is_default: bool
