"""workspace.db Phase 8: export jobs and audit-log filter indexes.

Revision ID: w0007
Revises: w0006
Create Date: 2026-12-01

Deviations from DATABASE.md §4.7 (documented there):
* ``source_file_id`` (the exported file) and ``source_version_no`` are stored so a job stays readable
  after its version is purged (only the current version is kept, ADR-037).
* ``file_name`` (output name), ``stored_relpath`` (download copy under ``exports/``), ``error_json``,
  ``size_bytes``, ``overwritten`` and ``purged_at`` (download copy cleaned up) are added.
* ``job_id`` has no foreign key: the job row is written by the runner, not in this transaction.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "w0007"
down_revision: str | None = "w0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL = [
    """CREATE TABLE export_jobs (
        id VARCHAR NOT NULL,
        source_file_id VARCHAR NOT NULL,
        export_type VARCHAR NOT NULL,
        format VARCHAR NOT NULL,
        source_version_id VARCHAR,
        source_version_no INTEGER NOT NULL,
        params_json VARCHAR NOT NULL,
        target VARCHAR NOT NULL,
        file_name VARCHAR NOT NULL,
        target_path VARCHAR,
        temp_relpath VARCHAR,
        stored_relpath VARCHAR,
        status VARCHAR NOT NULL,
        verification_report_json VARCHAR,
        error_json VARCHAR,
        sha256 VARCHAR,
        size_bytes INTEGER,
        overwritten BOOLEAN DEFAULT 0 NOT NULL,
        job_id VARCHAR,
        created_at VARCHAR NOT NULL,
        finished_at VARCHAR,
        purged_at VARCHAR,
        CONSTRAINT pk_export_jobs PRIMARY KEY (id),
        CONSTRAINT ck_export_jobs_export_type CHECK (export_type IN ('corrected_workbook','xls_converted')),
        CONSTRAINT ck_export_jobs_format CHECK (format IN ('xlsx','xlsm','csv')),
        CONSTRAINT ck_export_jobs_target CHECK (target IN ('download','export_folder')),
        CONSTRAINT ck_export_jobs_status
            CHECK (status IN ('queued','running','verifying','completed','failed','cancelled')),
        CONSTRAINT ck_export_jobs_params_json_valid CHECK (json_valid(params_json)),
        CONSTRAINT ck_export_jobs_verification_report_json_valid
            CHECK (verification_report_json IS NULL OR json_valid(verification_report_json)),
        CONSTRAINT ck_export_jobs_error_json_valid CHECK (error_json IS NULL OR json_valid(error_json)),
        CONSTRAINT fk_export_jobs_source_file_id_source_files FOREIGN KEY (source_file_id)
            REFERENCES source_files (id) ON DELETE CASCADE,
        CONSTRAINT fk_export_jobs_source_version_id_workbook_versions FOREIGN KEY (source_version_id)
            REFERENCES workbook_versions (id) ON DELETE SET NULL
    )""",
    "CREATE INDEX ix_export_jobs_source_file_id ON export_jobs (source_file_id)",
    "CREATE INDEX ix_export_jobs_status ON export_jobs (status)",
    "CREATE INDEX ix_audit_logs_event_type ON audit_logs (event_type)",
    "CREATE INDEX ix_audit_logs_source_file_id ON audit_logs (source_file_id)",
]


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP INDEX ix_audit_logs_source_file_id")
    op.execute("DROP INDEX ix_audit_logs_event_type")
    op.execute("DROP TABLE export_jobs")
