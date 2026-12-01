"""workspace.db Phase 7: reconciliation sessions/items and the primary record of a match group.

Revision ID: w0006
Revises: w0005
Create Date: 2026-12-01

Deviations from DATABASE.md (documented there, §4.5):
* One session per matching run (``UNIQUE(run_id)``): the session is the run's categorised view.
* Items store the per-field comparison at session time (``diff_json``) and the user's resolution
  (``resolution_json``); ``operation_id`` links an applied item to its ``reconcile_apply``.
* ``match_groups.primary_record_uid`` holds ``choose_primary`` (a decision, not an operation).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "w0006"
down_revision: str | None = "w0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CATEGORIES = "'only_source','only_target','identical','partial','missing_fields','conflict','duplicate'"

DDL = [
    "ALTER TABLE match_groups ADD COLUMN primary_record_uid VARCHAR"
    " REFERENCES records (uid) ON DELETE SET NULL",
    """CREATE TABLE reconciliation_sessions (
        id VARCHAR NOT NULL,
        run_id VARCHAR NOT NULL,
        source_worksheet_id VARCHAR NOT NULL,
        target_worksheet_id VARCHAR NOT NULL,
        fields_json VARCHAR NOT NULL,
        stats_json VARCHAR NOT NULL,
        created_at VARCHAR NOT NULL,
        CONSTRAINT pk_reconciliation_sessions PRIMARY KEY (id),
        CONSTRAINT uq_reconciliation_sessions_run_id UNIQUE (run_id),
        CONSTRAINT ck_reconciliation_sessions_fields_json_valid CHECK (json_valid(fields_json)),
        CONSTRAINT ck_reconciliation_sessions_stats_json_valid CHECK (json_valid(stats_json)),
        CONSTRAINT fk_reconciliation_sessions_run_id_matching_runs FOREIGN KEY (run_id)
            REFERENCES matching_runs (id) ON DELETE CASCADE,
        CONSTRAINT fk_reconciliation_sessions_source_worksheet_id_worksheets FOREIGN KEY (source_worksheet_id)
            REFERENCES worksheets (id) ON DELETE CASCADE,
        CONSTRAINT fk_reconciliation_sessions_target_worksheet_id_worksheets FOREIGN KEY (target_worksheet_id)
            REFERENCES worksheets (id) ON DELETE CASCADE
    )""",
    f"""CREATE TABLE reconciliation_items (
        id VARCHAR NOT NULL,
        session_id VARCHAR NOT NULL,
        seq INTEGER NOT NULL,
        category VARCHAR NOT NULL,
        left_record_uid VARCHAR,
        right_record_uid VARCHAR,
        left_row INTEGER,
        right_row INTEGER,
        candidate_id VARCHAR,
        group_id VARCHAR,
        score FLOAT,
        diff_json VARCHAR,
        resolution_json VARCHAR,
        status VARCHAR NOT NULL,
        operation_id VARCHAR,
        decided_at VARCHAR,
        CONSTRAINT pk_reconciliation_items PRIMARY KEY (id),
        CONSTRAINT ck_reconciliation_items_category CHECK (category IN ({CATEGORIES})),
        CONSTRAINT ck_reconciliation_items_status CHECK (status IN ('open','resolved','applied','skipped')),
        CONSTRAINT ck_reconciliation_items_side CHECK (left_record_uid IS NOT NULL OR right_record_uid IS NOT NULL),
        CONSTRAINT ck_reconciliation_items_diff_json_valid CHECK (diff_json IS NULL OR json_valid(diff_json)),
        CONSTRAINT ck_reconciliation_items_resolution_json_valid
            CHECK (resolution_json IS NULL OR json_valid(resolution_json)),
        CONSTRAINT fk_reconciliation_items_session_id_reconciliation_sessions FOREIGN KEY (session_id)
            REFERENCES reconciliation_sessions (id) ON DELETE CASCADE,
        CONSTRAINT fk_reconciliation_items_left_record_uid_records FOREIGN KEY (left_record_uid)
            REFERENCES records (uid) ON DELETE CASCADE,
        CONSTRAINT fk_reconciliation_items_right_record_uid_records FOREIGN KEY (right_record_uid)
            REFERENCES records (uid) ON DELETE CASCADE,
        CONSTRAINT fk_reconciliation_items_candidate_id_match_candidates FOREIGN KEY (candidate_id)
            REFERENCES match_candidates (id) ON DELETE SET NULL,
        CONSTRAINT fk_reconciliation_items_group_id_match_groups FOREIGN KEY (group_id)
            REFERENCES match_groups (id) ON DELETE SET NULL,
        CONSTRAINT fk_reconciliation_items_operation_id_operations FOREIGN KEY (operation_id)
            REFERENCES operations (id)
    )""",
    "CREATE INDEX ix_reconciliation_items_session_id_seq ON reconciliation_items (session_id, seq)",
    "CREATE INDEX ix_reconciliation_items_session_id_category ON reconciliation_items (session_id, category)",
    "CREATE INDEX ix_reconciliation_items_operation_id ON reconciliation_items (operation_id)",
]


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE reconciliation_items")
    op.execute("DROP TABLE reconciliation_sessions")
    op.execute("ALTER TABLE match_groups DROP COLUMN primary_record_uid")
