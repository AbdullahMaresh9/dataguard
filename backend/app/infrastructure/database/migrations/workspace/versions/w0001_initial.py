"""workspace.db initial schema: workspace row, append-only audit log, jobs (Phase 2).

Revision ID: w0001
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "w0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GENESIS = "0" * 64


def upgrade() -> None:
    op.create_table(
        "workspace",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("settings_json", sa.String(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("revision", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("ops_seq", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("audit_head_seq", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("audit_head_hash", sa.String(), server_default=sa.text(f"'{GENESIS}'"), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.CheckConstraint("json_valid(settings_json)", name="ck_workspace_settings_json_valid"),
        sa.CheckConstraint("revision >= 0", name="ck_workspace_revision_non_negative"),
        sa.CheckConstraint("audit_head_seq >= 0", name="ck_workspace_audit_head_seq_non_negative"),
        sa.PrimaryKeyConstraint("id", name="pk_workspace"),
    )
    # Single-row table (DATABASE.md §4.1).
    op.execute(
        "CREATE TRIGGER trg_workspace_single_row BEFORE INSERT ON workspace "
        "WHEN (SELECT count(*) FROM workspace) >= 1 "
        "BEGIN SELECT RAISE(ABORT, 'workspace table holds exactly one row'); END"
    )
    op.execute(
        "CREATE TRIGGER trg_workspace_no_delete BEFORE DELETE ON workspace "
        "BEGIN SELECT RAISE(ABORT, 'workspace row cannot be deleted'); END"
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("at", sa.String(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("operation_id", sa.String(), nullable=True),
        sa.Column("operation_item_id", sa.String(), nullable=True),
        sa.Column("source_file_id", sa.String(), nullable=True),
        sa.Column("worksheet_name", sa.String(), nullable=True),
        sa.Column("location", sa.String(), nullable=True),
        sa.Column("old_value", sa.String(), nullable=True),
        sa.Column("new_value", sa.String(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("approval_status", sa.String(), nullable=True),
        sa.Column("detail_json", sa.String(), nullable=True),
        sa.Column("result", sa.String(), nullable=False),
        sa.Column("rollback_status", sa.String(), nullable=False),
        sa.Column("prev_hash", sa.String(), nullable=False),
        sa.Column("entry_hash", sa.String(), nullable=False),
        sa.CheckConstraint("result IN ('success','failure')", name="ck_audit_logs_result"),
        sa.CheckConstraint(
            "rollback_status IN ('none','reverted','rolled_back')", name="ck_audit_logs_rollback_status"
        ),
        sa.CheckConstraint(
            "detail_json IS NULL OR json_valid(detail_json)", name="ck_audit_logs_detail_json_valid"
        ),
        sa.CheckConstraint("seq >= 1", name="ck_audit_logs_seq_positive"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
        sa.UniqueConstraint("seq", name="uq_audit_logs_seq"),
        sa.UniqueConstraint("entry_hash", name="uq_audit_logs_entry_hash"),
    )
    op.create_index("ix_audit_logs_operation_id", "audit_logs", ["operation_id"])
    op.create_index("ix_audit_logs_at", "audit_logs", ["at"])
    # Append-only (ADR-022): corrections are new events, never edits.
    op.execute(
        "CREATE TRIGGER trg_audit_logs_no_update BEFORE UPDATE ON audit_logs "
        "BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END"
    )
    op.execute(
        "CREATE TRIGGER trg_audit_logs_no_delete BEFORE DELETE ON audit_logs "
        "BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END"
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("progress", sa.Float(), server_default=sa.text("0"), nullable=False),
        sa.Column("stage_key", sa.String(), nullable=True),
        sa.Column("cancellable", sa.Boolean(), nullable=False),
        sa.Column("result_json", sa.String(), nullable=True),
        sa.Column("error_json", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("started_at", sa.String(), nullable=True),
        sa.Column("finished_at", sa.String(), nullable=True),
        sa.Column("heartbeat_at", sa.String(), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed','cancelling','cancelled','interrupted')",
            name="ck_jobs_status",
        ),
        sa.CheckConstraint("progress >= 0 AND progress <= 1", name="ck_jobs_progress_range"),
        sa.CheckConstraint(
            "result_json IS NULL OR json_valid(result_json)", name="ck_jobs_result_json_valid"
        ),
        sa.CheckConstraint("error_json IS NULL OR json_valid(error_json)", name="ck_jobs_error_json_valid"),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
    )
    op.create_index("ix_jobs_status", "jobs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_jobs_status", table_name="jobs")
    op.drop_table("jobs")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_delete")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_update")
    op.drop_index("ix_audit_logs_at", table_name="audit_logs")
    op.drop_index("ix_audit_logs_operation_id", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.execute("DROP TRIGGER IF EXISTS trg_workspace_no_delete")
    op.execute("DROP TRIGGER IF EXISTS trg_workspace_single_row")
    op.drop_table("workspace")
