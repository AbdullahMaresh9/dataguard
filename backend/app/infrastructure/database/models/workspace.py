"""workspace.db (DATABASE.md §3-4). Phase 2 tables: workspace, audit_logs, jobs.

``audit_logs.operation_id`` / ``source_file_id`` / ``operation_item_id`` are plain columns for now;
their foreign keys are added by the migration that creates the referenced tables (Phase 3/4).
"""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, Float, Index, Integer, String, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.domain.rules.audit_chain import GENESIS_HASH
from app.infrastructure.database.models.base import enum_check, json_check, new_metadata

JOB_STATUSES = ("queued", "running", "succeeded", "failed", "cancelling", "cancelled", "interrupted")
AUDIT_RESULTS = ("success", "failure")
ROLLBACK_STATUSES = ("none", "reverted", "rolled_back")


class WorkspaceBase(DeclarativeBase):
    metadata = new_metadata()


class WorkspaceRow(WorkspaceBase):
    """Exactly one row (enforced by triggers in the migration)."""

    __tablename__ = "workspace"
    __table_args__ = (
        json_check("settings_json", "settings_json_valid"),
        CheckConstraint("revision >= 0", name="revision_non_negative"),
        CheckConstraint("audit_head_seq >= 0", name="audit_head_seq_non_negative"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    settings_json: Mapped[str] = mapped_column(String, nullable=False, server_default=text("'{}'"))
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ops_seq: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    # Anchor of the audit hash chain: detects truncation of the newest entries.
    audit_head_seq: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    audit_head_hash: Mapped[str] = mapped_column(
        String, nullable=False, server_default=text(f"'{GENESIS_HASH}'")
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class AuditLogRow(WorkspaceBase):
    """Append-only (UPDATE/DELETE rejected by triggers), hash-chained (ADR-022)."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        enum_check("result", AUDIT_RESULTS, "result"),
        enum_check("rollback_status", ROLLBACK_STATUSES, "rollback_status"),
        json_check("detail_json", "detail_json_valid", nullable=True),
        CheckConstraint("seq >= 1", name="seq_positive"),
        Index("ix_audit_logs_operation_id", "operation_id"),
        Index("ix_audit_logs_at", "at"),
        Index("ix_audit_logs_event_type", "event_type"),
        Index("ix_audit_logs_source_file_id", "source_file_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    at: Mapped[str] = mapped_column(String, nullable=False)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    actor: Mapped[str] = mapped_column(String, nullable=False)
    operation_id: Mapped[str | None] = mapped_column(String, nullable=True)
    operation_item_id: Mapped[str | None] = mapped_column(String, nullable=True)
    source_file_id: Mapped[str | None] = mapped_column(String, nullable=True)
    worksheet_name: Mapped[str | None] = mapped_column(String, nullable=True)
    location: Mapped[str | None] = mapped_column(String, nullable=True)
    old_value: Mapped[str | None] = mapped_column(String, nullable=True)
    new_value: Mapped[str | None] = mapped_column(String, nullable=True)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    approval_status: Mapped[str | None] = mapped_column(String, nullable=True)
    detail_json: Mapped[str | None] = mapped_column(String, nullable=True)
    result: Mapped[str] = mapped_column(String, nullable=False)
    rollback_status: Mapped[str] = mapped_column(String, nullable=False)
    prev_hash: Mapped[str] = mapped_column(String, nullable=False)
    entry_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)


class JobRow(WorkspaceBase):
    __tablename__ = "jobs"
    __table_args__ = (
        enum_check("status", JOB_STATUSES, "status"),
        CheckConstraint("progress >= 0 AND progress <= 1", name="progress_range"),
        json_check("result_json", "result_json_valid", nullable=True),
        json_check("error_json", "error_json_valid", nullable=True),
        Index("ix_jobs_status", "status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    progress: Mapped[float] = mapped_column(Float, nullable=False, server_default=text("0"))
    stage_key: Mapped[str | None] = mapped_column(String, nullable=True)
    cancellable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    result_json: Mapped[str | None] = mapped_column(String, nullable=True)
    error_json: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    started_at: Mapped[str | None] = mapped_column(String, nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)
    heartbeat_at: Mapped[str | None] = mapped_column(String, nullable=True)
