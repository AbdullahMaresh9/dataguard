"""workspace.db Phase 4: view snapshots for the grid (server-side sort/filter/search) and the
undo/redo position of operations.

Revision ID: w0003
Revises: w0002
Create Date: 2026-12-01

Notes
* ``view_rows.rid`` stores ``records.rid`` (INTEGER) instead of ``record_uid``: a 500k-row view is
  ~6MB instead of ~30MB. No FK on it: views are disposable snapshots, purged when the workspace is
  opened and capped per worksheet; a record removed by re-analysis cascades through its worksheet.
* ``operations.history_state``: ``done`` (on the undo stack), ``undone`` (on the redo stack),
  ``dropped`` (left the history: redo discarded by a newer edit, or the file was restored to its
  original). NULL for operations that are not user actions (``compensation``).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "w0003"
down_revision: str | None = "w0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE operations ADD COLUMN history_state VARCHAR "
        "CONSTRAINT ck_operations_history_state "
        "CHECK (history_state IS NULL OR history_state IN ('done','undone','dropped'))"
    )
    op.create_index("ix_operations_history_state_seq", "operations", ["history_state", "seq"], unique=False)
    op.create_table(
        "view_snapshots",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("worksheet_id", sa.String(), nullable=False),
        sa.Column("spec_json", sa.String(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("materialized", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.CheckConstraint("json_valid(spec_json)", name=op.f("ck_view_snapshots_spec_json_valid")),
        sa.CheckConstraint("materialized IN (0,1)", name=op.f("ck_view_snapshots_materialized_bool")),
        sa.CheckConstraint("row_count >= 0", name=op.f("ck_view_snapshots_row_count_non_negative")),
        sa.ForeignKeyConstraint(
            ["worksheet_id"],
            ["worksheets.id"],
            name=op.f("fk_view_snapshots_worksheet_id_worksheets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_view_snapshots")),
    )
    op.create_index("ix_view_snapshots_worksheet_id", "view_snapshots", ["worksheet_id"], unique=False)
    op.execute(
        "CREATE TABLE view_rows ("
        "view_id VARCHAR NOT NULL, position INTEGER NOT NULL, rid INTEGER NOT NULL, "
        "CONSTRAINT pk_view_rows PRIMARY KEY (view_id, position), "
        "CONSTRAINT fk_view_rows_view_id_view_snapshots FOREIGN KEY (view_id) "
        "REFERENCES view_snapshots (id) ON DELETE CASCADE"
        ") WITHOUT ROWID"
    )
    op.create_index("ix_view_rows_view_id_rid", "view_rows", ["view_id", "rid"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_view_rows_view_id_rid", table_name="view_rows")
    op.drop_table("view_rows")
    op.drop_index("ix_view_snapshots_worksheet_id", table_name="view_snapshots")
    op.drop_table("view_snapshots")
    op.drop_index("ix_operations_history_state_seq", table_name="operations")
    op.execute("ALTER TABLE operations DROP COLUMN history_state")
