"""workspace.db Phase 8.1: whole-row/column deletion and reusable matching rule templates.

Revision ID: w0008
Revises: w0007
Create Date: 2026-12-01

* ADR-036 is amended (owner decision, Phase 8.1): rows and columns may now be deleted by a
  structural edit. A record's position (``origin_row`` = ``current_row``, the ``row_fixed`` check is
  kept) is its row in the *current* version; it is renumbered when rows above it are deleted, and a
  deleted record keeps its uid (history, matching results) but moves to the negative position
  ``-rid`` (soft delete: every grid/matching/quality query reads positive positions only). The
  sheet of a record still never changes.
* ``structure_edits`` keeps what one deletion did, with what is needed to undo it (``undo_json``)
  and the version it was made from (kept until the edit can no longer be undone).
* ``matching_templates`` keeps the comparison fields of a profile by *header name*, so they can be
  applied again to other files (profiles themselves stay bound to two worksheets).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "w0008"
down_revision: str | None = "w0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL = [
    "DROP TRIGGER trg_records_fixed_position",
    "CREATE TRIGGER trg_records_fixed_sheet BEFORE UPDATE OF worksheet_id ON records "
    "BEGIN SELECT RAISE(ABORT, 'record sheet is immutable'); END",
    """CREATE TABLE structure_edits (
        id VARCHAR NOT NULL,
        source_file_id VARCHAR NOT NULL,
        worksheet_id VARCHAR NOT NULL,
        axis VARCHAR NOT NULL,
        indexes_json VARCHAR NOT NULL,
        status VARCHAR NOT NULL,
        base_version_id VARCHAR NOT NULL,
        base_relpath VARCHAR NOT NULL,
        new_version_id VARCHAR NOT NULL,
        save_id VARCHAR NOT NULL,
        undo_json VARCHAR NOT NULL,
        report_json VARCHAR NOT NULL,
        created_at VARCHAR NOT NULL,
        undone_at VARCHAR,
        CONSTRAINT pk_structure_edits PRIMARY KEY (id),
        CONSTRAINT ck_structure_edits_axis CHECK (axis IN ('row','col')),
        CONSTRAINT ck_structure_edits_status CHECK (status IN ('applied','undone','reverted')),
        CONSTRAINT ck_structure_edits_indexes_json_valid CHECK (json_valid(indexes_json)),
        CONSTRAINT ck_structure_edits_undo_json_valid CHECK (json_valid(undo_json)),
        CONSTRAINT ck_structure_edits_report_json_valid CHECK (json_valid(report_json)),
        CONSTRAINT fk_structure_edits_source_file_id_source_files FOREIGN KEY (source_file_id)
            REFERENCES source_files (id) ON DELETE CASCADE,
        CONSTRAINT fk_structure_edits_worksheet_id_worksheets FOREIGN KEY (worksheet_id)
            REFERENCES worksheets (id) ON DELETE CASCADE
    )""",
    "CREATE INDEX ix_structure_edits_source_file_id ON structure_edits (source_file_id)",
    """CREATE TABLE matching_templates (
        id VARCHAR NOT NULL,
        name VARCHAR NOT NULL,
        purpose VARCHAR NOT NULL,
        fields_json VARCHAR NOT NULL,
        settings_json VARCHAR NOT NULL,
        source_profile_id VARCHAR,
        use_count INTEGER DEFAULT 0 NOT NULL,
        created_at VARCHAR NOT NULL,
        updated_at VARCHAR NOT NULL,
        CONSTRAINT pk_matching_templates PRIMARY KEY (id),
        CONSTRAINT uq_matching_templates_name UNIQUE (name),
        CONSTRAINT ck_matching_templates_fields_json_valid CHECK (json_valid(fields_json)),
        CONSTRAINT ck_matching_templates_settings_json_valid CHECK (json_valid(settings_json))
    )""",
]


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE matching_templates")
    op.execute("DROP INDEX ix_structure_edits_source_file_id")
    op.execute("DROP TABLE structure_edits")
    op.execute("DROP TRIGGER trg_records_fixed_sheet")
    op.execute(
        "CREATE TRIGGER trg_records_fixed_position BEFORE UPDATE OF worksheet_id, origin_row ON records "
        "BEGIN SELECT RAISE(ABORT, 'record position is immutable'); END"
    )
