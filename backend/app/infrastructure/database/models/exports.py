"""workspace.db — export jobs (DATABASE.md §4.7; created by migration w0007)."""

from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.models.base import enum_check, json_check
from app.infrastructure.database.models.workspace import WorkspaceBase

EXPORT_TYPES = ("corrected_workbook", "xls_converted")
EXPORT_FORMATS = ("xlsx", "xlsm", "csv")
EXPORT_TARGETS = ("download", "export_folder")
EXPORT_STATUSES = ("queued", "running", "verifying", "completed", "failed", "cancelled")


class ExportJobRow(WorkspaceBase):
    __tablename__ = "export_jobs"
    __table_args__ = (
        enum_check("export_type", EXPORT_TYPES, "export_type"),
        enum_check("format", EXPORT_FORMATS, "format"),
        enum_check("target", EXPORT_TARGETS, "target"),
        enum_check("status", EXPORT_STATUSES, "status"),
        json_check("params_json", "params_json_valid"),
        json_check("verification_report_json", "verification_report_json_valid", nullable=True),
        json_check("error_json", "error_json_valid", nullable=True),
        Index("ix_export_jobs_source_file_id", "source_file_id"),
        Index("ix_export_jobs_status", "status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source_file_id: Mapped[str] = mapped_column(
        ForeignKey("source_files.id", ondelete="CASCADE"), nullable=False
    )
    export_type: Mapped[str] = mapped_column(String, nullable=False)
    format: Mapped[str] = mapped_column(String, nullable=False)
    source_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("workbook_versions.id", ondelete="SET NULL"), nullable=True
    )
    source_version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    params_json: Mapped[str] = mapped_column(String, nullable=False)
    target: Mapped[str] = mapped_column(String, nullable=False)
    file_name: Mapped[str] = mapped_column(String, nullable=False)
    target_path: Mapped[str | None] = mapped_column(String, nullable=True)
    temp_relpath: Mapped[str | None] = mapped_column(String, nullable=True)
    stored_relpath: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    verification_report_json: Mapped[str | None] = mapped_column(String, nullable=True)
    error_json: Mapped[str | None] = mapped_column(String, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overwritten: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("0"))
    job_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)
    purged_at: Mapped[str | None] = mapped_column(String, nullable=True)
