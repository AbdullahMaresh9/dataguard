"""ORM models for data quality (migration w0004; DATABASE.md §4.2-4.4)."""

from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.models.workspace import WorkspaceBase


class CanonicalFieldRow(WorkspaceBase):
    __tablename__ = "canonical_fields"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    label_ar: Mapped[str] = mapped_column(String, nullable=False)
    label_en: Mapped[str | None] = mapped_column(String, nullable=True)
    semantic_type: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ColumnMappingRow(WorkspaceBase):
    __tablename__ = "column_mappings"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    worksheet_id: Mapped[str] = mapped_column(ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=False)
    col_index: Mapped[int] = mapped_column(Integer, nullable=False)
    canonical_field_id: Mapped[str] = mapped_column(
        ForeignKey("canonical_fields.id", ondelete="CASCADE"), nullable=False
    )
    method: Mapped[str] = mapped_column(String, nullable=False)
    suggestion_score: Mapped[float | None] = mapped_column(Float, nullable=True)


class ValidationProfileRow(WorkspaceBase):
    __tablename__ = "validation_profiles"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    is_default: Mapped[int] = mapped_column(Integer, nullable=False)
    archived: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class ValidationRuleRow(WorkspaceBase):
    __tablename__ = "validation_rules"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("validation_profiles.id", ondelete="CASCADE"), nullable=False
    )
    rule_type: Mapped[str] = mapped_column(String, nullable=False)
    scope: Mapped[str] = mapped_column(String, nullable=False)
    canonical_field_id: Mapped[str | None] = mapped_column(
        ForeignKey("canonical_fields.id", ondelete="CASCADE"), nullable=True
    )
    worksheet_id: Mapped[str | None] = mapped_column(
        ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=True
    )
    col_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    params_json: Mapped[str] = mapped_column(String, nullable=False)
    severity: Mapped[str] = mapped_column(String, nullable=False)
    enabled: Mapped[int] = mapped_column(Integer, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)


class _RunColumns:
    id: Mapped[str] = mapped_column(String, primary_key=True)
    profile_snapshot_json: Mapped[str] = mapped_column(String, nullable=False)
    scope_json: Mapped[str] = mapped_column(String, nullable=False)
    job_id: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    stats_json: Mapped[str] = mapped_column(String, nullable=False)
    started_at: Mapped[str] = mapped_column(String, nullable=False)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)


class ValidationRunRow(_RunColumns, WorkspaceBase):
    __tablename__ = "validation_runs"

    profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("validation_profiles.id", ondelete="SET NULL"), nullable=True
    )


class ValidationIssueRow(WorkspaceBase):
    __tablename__ = "validation_issues"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("validation_runs.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    rule_id: Mapped[str] = mapped_column(String, nullable=False)
    rule_type: Mapped[str] = mapped_column(String, nullable=False)
    severity: Mapped[str] = mapped_column(String, nullable=False)
    source_file_id: Mapped[str] = mapped_column(ForeignKey("source_files.id"), nullable=False)
    worksheet_id: Mapped[str] = mapped_column(ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=False)
    record_uid: Mapped[str | None] = mapped_column(
        ForeignKey("records.uid", ondelete="CASCADE"), nullable=True
    )
    cell_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    row_num: Mapped[int | None] = mapped_column(Integer, nullable=True)
    col_num: Mapped[int | None] = mapped_column(Integer, nullable=True)
    original_value: Mapped[str | None] = mapped_column(String, nullable=True)
    explanation_key: Mapped[str] = mapped_column(String, nullable=False)
    explanation_params_json: Mapped[str | None] = mapped_column(String, nullable=True)
    suggested_value: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    resolved_by_op_id: Mapped[str | None] = mapped_column(ForeignKey("operations.id"), nullable=True)


class CleaningProfileRow(WorkspaceBase):
    __tablename__ = "cleaning_profiles"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    is_default: Mapped[int] = mapped_column(Integer, nullable=False)
    archived: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class CleaningRuleRow(WorkspaceBase):
    __tablename__ = "cleaning_rules"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("cleaning_profiles.id", ondelete="CASCADE"), nullable=False
    )
    rule_type: Mapped[str] = mapped_column(String, nullable=False)
    target_json: Mapped[str] = mapped_column(String, nullable=False)
    params_json: Mapped[str] = mapped_column(String, nullable=False)
    enabled: Mapped[int] = mapped_column(Integer, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)


class CleaningRunRow(_RunColumns, WorkspaceBase):
    __tablename__ = "cleaning_runs"

    profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("cleaning_profiles.id", ondelete="SET NULL"), nullable=True
    )


class CleaningProposalRow(WorkspaceBase):
    __tablename__ = "cleaning_proposals"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("cleaning_runs.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    source_file_id: Mapped[str] = mapped_column(ForeignKey("source_files.id"), nullable=False)
    worksheet_id: Mapped[str] = mapped_column(ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=False)
    record_uid: Mapped[str] = mapped_column(ForeignKey("records.uid", ondelete="CASCADE"), nullable=False)
    row_num: Mapped[int] = mapped_column(Integer, nullable=False)
    col_index: Mapped[int] = mapped_column(Integer, nullable=False)
    cell_ref: Mapped[str] = mapped_column(String, nullable=False)
    original_value: Mapped[str] = mapped_column(String, nullable=False)
    base_value_hash: Mapped[str] = mapped_column(String, nullable=False)
    proposed_value: Mapped[str] = mapped_column(String, nullable=False)
    applied_rules_json: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    operation_id: Mapped[str | None] = mapped_column(ForeignKey("operations.id"), nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)
