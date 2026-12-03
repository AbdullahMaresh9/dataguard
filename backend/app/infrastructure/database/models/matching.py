"""ORM models for matching (w0005) and reconciliation (w0006); DATABASE.md §4.5."""

from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.models.workspace import WorkspaceBase


class MatchingProfileRow(WorkspaceBase):
    __tablename__ = "matching_profiles"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    purpose: Mapped[str] = mapped_column(String, nullable=False)
    source_worksheet_id: Mapped[str] = mapped_column(
        ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=False
    )
    target_worksheet_id: Mapped[str | None] = mapped_column(
        ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=True
    )
    thresholds_json: Mapped[str] = mapped_column(String, nullable=False)
    blocking_json: Mapped[str] = mapped_column(String, nullable=False)
    missing_value_policy: Mapped[str] = mapped_column(String, nullable=False)
    archived: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class MatchingRuleRow(WorkspaceBase):
    __tablename__ = "matching_rules"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("matching_profiles.id", ondelete="CASCADE"), nullable=False
    )
    source_col: Mapped[int] = mapped_column(Integer, nullable=False)
    target_col: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String, nullable=False)
    comparator: Mapped[str] = mapped_column(String, nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    required: Mapped[int] = mapped_column(Integer, nullable=False)
    field_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    normalization_json: Mapped[str] = mapped_column(String, nullable=False)
    missing_policy: Mapped[str | None] = mapped_column(String, nullable=True)
    conflict_policy: Mapped[str] = mapped_column(String, nullable=False)
    params_json: Mapped[str] = mapped_column(String, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)


class MatchingRunRow(WorkspaceBase):
    __tablename__ = "matching_runs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("matching_profiles.id", ondelete="SET NULL"), nullable=True
    )
    profile_snapshot_json: Mapped[str] = mapped_column(String, nullable=False)
    job_id: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    stats_json: Mapped[str] = mapped_column(String, nullable=False)
    started_at: Mapped[str] = mapped_column(String, nullable=False)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)


class MatchGroupRow(WorkspaceBase):
    __tablename__ = "match_groups"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("matching_runs.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    group_type: Mapped[str] = mapped_column(String, nullable=False)
    classification: Mapped[str] = mapped_column(String, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, nullable=False)
    min_pair_score: Mapped[float] = mapped_column(Float, nullable=False)
    left_count: Mapped[int] = mapped_column(Integer, nullable=False)
    right_count: Mapped[int] = mapped_column(Integer, nullable=False)
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    cohesion_flag: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)
    decision_op_id: Mapped[str | None] = mapped_column(ForeignKey("operations.id"), nullable=True)
    primary_record_uid: Mapped[str | None] = mapped_column(
        ForeignKey("records.uid", ondelete="SET NULL"), nullable=True
    )


class MatchCandidateRow(WorkspaceBase):
    __tablename__ = "match_candidates"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("matching_runs.id", ondelete="CASCADE"), nullable=False)
    group_id: Mapped[str] = mapped_column(ForeignKey("match_groups.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    left_record_uid: Mapped[str] = mapped_column(
        ForeignKey("records.uid", ondelete="CASCADE"), nullable=False
    )
    right_record_uid: Mapped[str] = mapped_column(
        ForeignKey("records.uid", ondelete="CASCADE"), nullable=False
    )
    left_row: Mapped[int] = mapped_column(Integer, nullable=False)
    right_row: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    coverage: Mapped[float] = mapped_column(Float, nullable=False)
    classification: Mapped[str] = mapped_column(String, nullable=False)
    reasons_json: Mapped[str] = mapped_column(String, nullable=False)
    flags_json: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)


class ReconciliationSessionRow(WorkspaceBase):
    __tablename__ = "reconciliation_sessions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("matching_runs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    source_worksheet_id: Mapped[str] = mapped_column(
        ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=False
    )
    target_worksheet_id: Mapped[str] = mapped_column(
        ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=False
    )
    fields_json: Mapped[str] = mapped_column(String, nullable=False)
    stats_json: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ReconciliationItemRow(WorkspaceBase):
    __tablename__ = "reconciliation_items"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("reconciliation_sessions.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    left_record_uid: Mapped[str | None] = mapped_column(
        ForeignKey("records.uid", ondelete="CASCADE"), nullable=True
    )
    right_record_uid: Mapped[str | None] = mapped_column(
        ForeignKey("records.uid", ondelete="CASCADE"), nullable=True
    )
    left_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    right_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    candidate_id: Mapped[str | None] = mapped_column(
        ForeignKey("match_candidates.id", ondelete="SET NULL"), nullable=True
    )
    group_id: Mapped[str | None] = mapped_column(
        ForeignKey("match_groups.id", ondelete="SET NULL"), nullable=True
    )
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    diff_json: Mapped[str | None] = mapped_column(String, nullable=True)
    resolution_json: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    operation_id: Mapped[str | None] = mapped_column(ForeignKey("operations.id"), nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)


class MatchingTemplateRow(WorkspaceBase):
    """Comparison fields kept by header name, reusable on other files (w0008)."""

    __tablename__ = "matching_templates"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    purpose: Mapped[str] = mapped_column(String, nullable=False)
    fields_json: Mapped[str] = mapped_column(String, nullable=False)
    settings_json: Mapped[str] = mapped_column(String, nullable=False)
    source_profile_id: Mapped[str | None] = mapped_column(String, nullable=True)
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
