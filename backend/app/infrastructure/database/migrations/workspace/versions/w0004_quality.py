"""workspace.db Phase 5: canonical fields + column mappings, validation and cleaning profiles, runs,
issues and proposals (DATABASE.md §4.2-4.4).

Revision ID: w0004
Revises: w0003
Create Date: 2026-12-01

Deviations from DATABASE.md (documented there):
* Columns are referenced by ``(worksheet_id, col_index)`` instead of ``worksheet_column_id``:
  ``worksheet_columns`` rows are rebuilt when a header row changes, the column position is stable.
* "Two columns of one sheet mapped to the same field" is ``UNIQUE(worksheet_id, canonical_field_id)``
  instead of a trigger.
* Issues keep ``rule_id`` without a foreign key: the run stores a snapshot of its rules
  (``profile_snapshot_json``) so results stay explainable after the profile is edited.
* Profiles have ``archived``: a profile with runs is archived instead of deleted (API §7).
* Everything that points at a worksheet or record cascades: re-analysing a file (header change)
  removes its old results together with its old records.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "w0004"
down_revision: str | None = "w0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEMANTIC = "'identifier','name','phone','email','date','number','text','category'"
VALIDATION_TYPES = (
    "'required','empty_cell','text_length','word_count','name_completeness','numeric_range',"
    "'date_valid','email','phone','unique','allowed_values','regex','custom_column','cross_field',"
    "'numeric_precision','invisible_chars'"
)
CLEANING_TYPES = (
    "'trim','collapse_spaces','nbsp','invisible_chars','bidi_marks','alef_normalize','alef_maqsura',"
    "'taa_marbuta','hamza_carriers','tatweel','diacritics','arabic_digits','persian_letters',"
    "'presentation_forms','numeric_text','date_format','custom_regex_replace'"
)
RUN_STATUSES = "'queued','running','completed','failed','cancelled','superseded'"

DDL = [
    f"""CREATE TABLE canonical_fields (
        id VARCHAR NOT NULL,
        key VARCHAR NOT NULL,
        label_ar VARCHAR NOT NULL,
        label_en VARCHAR,
        semantic_type VARCHAR NOT NULL,
        created_at VARCHAR NOT NULL,
        CONSTRAINT pk_canonical_fields PRIMARY KEY (id),
        CONSTRAINT uq_canonical_fields_key UNIQUE (key),
        CONSTRAINT ck_canonical_fields_semantic_type CHECK (semantic_type IN ({SEMANTIC}))
    )""",
    """CREATE TABLE column_mappings (
        id VARCHAR NOT NULL,
        worksheet_id VARCHAR NOT NULL,
        col_index INTEGER NOT NULL,
        canonical_field_id VARCHAR NOT NULL,
        method VARCHAR NOT NULL,
        suggestion_score FLOAT,
        CONSTRAINT pk_column_mappings PRIMARY KEY (id),
        CONSTRAINT uq_column_mappings_worksheet_id_col_index UNIQUE (worksheet_id, col_index),
        CONSTRAINT uq_column_mappings_worksheet_id_canonical_field_id UNIQUE (worksheet_id, canonical_field_id),
        CONSTRAINT ck_column_mappings_method CHECK (method IN ('manual','suggested_accepted')),
        CONSTRAINT ck_column_mappings_col_index_range CHECK (col_index BETWEEN 1 AND 16384),
        CONSTRAINT fk_column_mappings_worksheet_id_worksheets FOREIGN KEY (worksheet_id)
            REFERENCES worksheets (id) ON DELETE CASCADE,
        CONSTRAINT fk_column_mappings_canonical_field_id_canonical_fields FOREIGN KEY (canonical_field_id)
            REFERENCES canonical_fields (id) ON DELETE CASCADE
    )""",
    "CREATE INDEX ix_column_mappings_canonical_field_id ON column_mappings (canonical_field_id)",
    """CREATE TABLE validation_profiles (
        id VARCHAR NOT NULL,
        name VARCHAR NOT NULL,
        description VARCHAR,
        is_default INTEGER NOT NULL,
        archived INTEGER NOT NULL DEFAULT 0,
        version INTEGER NOT NULL,
        updated_at VARCHAR NOT NULL,
        CONSTRAINT pk_validation_profiles PRIMARY KEY (id),
        CONSTRAINT uq_validation_profiles_name UNIQUE (name),
        CONSTRAINT ck_validation_profiles_is_default_bool CHECK (is_default IN (0,1)),
        CONSTRAINT ck_validation_profiles_archived_bool CHECK (archived IN (0,1))
    )""",
    f"""CREATE TABLE validation_rules (
        id VARCHAR NOT NULL,
        profile_id VARCHAR NOT NULL,
        rule_type VARCHAR NOT NULL,
        scope VARCHAR NOT NULL,
        canonical_field_id VARCHAR,
        worksheet_id VARCHAR,
        col_index INTEGER,
        params_json VARCHAR NOT NULL,
        severity VARCHAR NOT NULL,
        enabled INTEGER NOT NULL,
        order_index INTEGER NOT NULL,
        CONSTRAINT pk_validation_rules PRIMARY KEY (id),
        CONSTRAINT ck_validation_rules_rule_type CHECK (rule_type IN ({VALIDATION_TYPES})),
        CONSTRAINT ck_validation_rules_scope CHECK (scope IN ('file','sheet','column','row','cell')),
        CONSTRAINT ck_validation_rules_severity CHECK (severity IN ('critical','warning','info')),
        CONSTRAINT ck_validation_rules_enabled_bool CHECK (enabled IN (0,1)),
        CONSTRAINT ck_validation_rules_params_json_valid CHECK (json_valid(params_json)),
        CONSTRAINT ck_validation_rules_target CHECK (scope IN ('file','sheet')
            OR canonical_field_id IS NOT NULL OR (worksheet_id IS NOT NULL AND col_index IS NOT NULL)),
        CONSTRAINT fk_validation_rules_profile_id_validation_profiles FOREIGN KEY (profile_id)
            REFERENCES validation_profiles (id) ON DELETE CASCADE,
        CONSTRAINT fk_validation_rules_canonical_field_id_canonical_fields FOREIGN KEY (canonical_field_id)
            REFERENCES canonical_fields (id) ON DELETE CASCADE,
        CONSTRAINT fk_validation_rules_worksheet_id_worksheets FOREIGN KEY (worksheet_id)
            REFERENCES worksheets (id) ON DELETE CASCADE
    )""",
    "CREATE INDEX ix_validation_rules_profile_id ON validation_rules (profile_id)",
    f"""CREATE TABLE validation_runs (
        id VARCHAR NOT NULL,
        profile_id VARCHAR,
        profile_snapshot_json VARCHAR NOT NULL,
        scope_json VARCHAR NOT NULL,
        job_id VARCHAR,
        status VARCHAR NOT NULL,
        stats_json VARCHAR NOT NULL,
        started_at VARCHAR NOT NULL,
        finished_at VARCHAR,
        CONSTRAINT pk_validation_runs PRIMARY KEY (id),
        CONSTRAINT ck_validation_runs_status CHECK (status IN ({RUN_STATUSES})),
        CONSTRAINT ck_validation_runs_profile_snapshot_json_valid CHECK (json_valid(profile_snapshot_json)),
        CONSTRAINT ck_validation_runs_scope_json_valid CHECK (json_valid(scope_json)),
        CONSTRAINT ck_validation_runs_stats_json_valid CHECK (json_valid(stats_json)),
        CONSTRAINT fk_validation_runs_profile_id_validation_profiles FOREIGN KEY (profile_id)
            REFERENCES validation_profiles (id) ON DELETE SET NULL
    )""",
    """CREATE TABLE validation_issues (
        id VARCHAR NOT NULL,
        run_id VARCHAR NOT NULL,
        seq INTEGER NOT NULL,
        rule_id VARCHAR NOT NULL,
        rule_type VARCHAR NOT NULL,
        severity VARCHAR NOT NULL,
        source_file_id VARCHAR NOT NULL,
        worksheet_id VARCHAR NOT NULL,
        record_uid VARCHAR,
        cell_ref VARCHAR,
        row_num INTEGER,
        col_num INTEGER,
        original_value VARCHAR,
        explanation_key VARCHAR NOT NULL,
        explanation_params_json VARCHAR,
        suggested_value VARCHAR,
        status VARCHAR NOT NULL,
        status_reason VARCHAR,
        resolved_by_op_id VARCHAR,
        CONSTRAINT pk_validation_issues PRIMARY KEY (id),
        CONSTRAINT ck_validation_issues_severity CHECK (severity IN ('critical','warning','info')),
        CONSTRAINT ck_validation_issues_status CHECK (status IN ('open','resolved','ignored','superseded')),
        CONSTRAINT ck_validation_issues_original_value_valid CHECK (original_value IS NULL OR json_valid(original_value)),
        CONSTRAINT ck_validation_issues_suggested_value_valid CHECK (suggested_value IS NULL OR json_valid(suggested_value)),
        CONSTRAINT ck_validation_issues_explanation_params_json_valid
            CHECK (explanation_params_json IS NULL OR json_valid(explanation_params_json)),
        CONSTRAINT fk_validation_issues_run_id_validation_runs FOREIGN KEY (run_id)
            REFERENCES validation_runs (id) ON DELETE CASCADE,
        CONSTRAINT fk_validation_issues_source_file_id_source_files FOREIGN KEY (source_file_id)
            REFERENCES source_files (id),
        CONSTRAINT fk_validation_issues_worksheet_id_worksheets FOREIGN KEY (worksheet_id)
            REFERENCES worksheets (id) ON DELETE CASCADE,
        CONSTRAINT fk_validation_issues_record_uid_records FOREIGN KEY (record_uid)
            REFERENCES records (uid) ON DELETE CASCADE,
        CONSTRAINT fk_validation_issues_resolved_by_op_id_operations FOREIGN KEY (resolved_by_op_id)
            REFERENCES operations (id)
    )""",
    "CREATE INDEX ix_validation_issues_run_id_seq ON validation_issues (run_id, seq)",
    "CREATE INDEX ix_validation_issues_run_id_severity_status ON validation_issues (run_id, severity, status)",
    "CREATE INDEX ix_validation_issues_worksheet_id_row_num_col_num ON validation_issues (worksheet_id, row_num, col_num)",
    "CREATE INDEX ix_validation_issues_record_uid ON validation_issues (record_uid)",
    """CREATE TABLE cleaning_profiles (
        id VARCHAR NOT NULL,
        name VARCHAR NOT NULL,
        description VARCHAR,
        is_default INTEGER NOT NULL,
        archived INTEGER NOT NULL DEFAULT 0,
        version INTEGER NOT NULL,
        updated_at VARCHAR NOT NULL,
        CONSTRAINT pk_cleaning_profiles PRIMARY KEY (id),
        CONSTRAINT uq_cleaning_profiles_name UNIQUE (name),
        CONSTRAINT ck_cleaning_profiles_is_default_bool CHECK (is_default IN (0,1)),
        CONSTRAINT ck_cleaning_profiles_archived_bool CHECK (archived IN (0,1))
    )""",
    f"""CREATE TABLE cleaning_rules (
        id VARCHAR NOT NULL,
        profile_id VARCHAR NOT NULL,
        rule_type VARCHAR NOT NULL,
        target_json VARCHAR NOT NULL,
        params_json VARCHAR NOT NULL,
        enabled INTEGER NOT NULL,
        order_index INTEGER NOT NULL,
        CONSTRAINT pk_cleaning_rules PRIMARY KEY (id),
        CONSTRAINT ck_cleaning_rules_rule_type CHECK (rule_type IN ({CLEANING_TYPES})),
        CONSTRAINT ck_cleaning_rules_enabled_bool CHECK (enabled IN (0,1)),
        CONSTRAINT ck_cleaning_rules_target_json_valid CHECK (json_valid(target_json)),
        CONSTRAINT ck_cleaning_rules_params_json_valid CHECK (json_valid(params_json)),
        CONSTRAINT fk_cleaning_rules_profile_id_cleaning_profiles FOREIGN KEY (profile_id)
            REFERENCES cleaning_profiles (id) ON DELETE CASCADE
    )""",
    "CREATE INDEX ix_cleaning_rules_profile_id ON cleaning_rules (profile_id)",
    f"""CREATE TABLE cleaning_runs (
        id VARCHAR NOT NULL,
        profile_id VARCHAR,
        profile_snapshot_json VARCHAR NOT NULL,
        scope_json VARCHAR NOT NULL,
        job_id VARCHAR,
        status VARCHAR NOT NULL,
        stats_json VARCHAR NOT NULL,
        started_at VARCHAR NOT NULL,
        finished_at VARCHAR,
        CONSTRAINT pk_cleaning_runs PRIMARY KEY (id),
        CONSTRAINT ck_cleaning_runs_status CHECK (status IN ({RUN_STATUSES})),
        CONSTRAINT ck_cleaning_runs_profile_snapshot_json_valid CHECK (json_valid(profile_snapshot_json)),
        CONSTRAINT ck_cleaning_runs_scope_json_valid CHECK (json_valid(scope_json)),
        CONSTRAINT ck_cleaning_runs_stats_json_valid CHECK (json_valid(stats_json)),
        CONSTRAINT fk_cleaning_runs_profile_id_cleaning_profiles FOREIGN KEY (profile_id)
            REFERENCES cleaning_profiles (id) ON DELETE SET NULL
    )""",
    """CREATE TABLE cleaning_proposals (
        id VARCHAR NOT NULL,
        run_id VARCHAR NOT NULL,
        seq INTEGER NOT NULL,
        source_file_id VARCHAR NOT NULL,
        worksheet_id VARCHAR NOT NULL,
        record_uid VARCHAR NOT NULL,
        row_num INTEGER NOT NULL,
        col_index INTEGER NOT NULL,
        cell_ref VARCHAR NOT NULL,
        original_value VARCHAR NOT NULL,
        base_value_hash VARCHAR NOT NULL,
        proposed_value VARCHAR NOT NULL,
        applied_rules_json VARCHAR NOT NULL,
        status VARCHAR NOT NULL,
        operation_id VARCHAR,
        decided_at VARCHAR,
        CONSTRAINT pk_cleaning_proposals PRIMARY KEY (id),
        CONSTRAINT uq_cleaning_proposals_run_id_record_uid_col_index UNIQUE (run_id, record_uid, col_index),
        CONSTRAINT ck_cleaning_proposals_status
            CHECK (status IN ('proposed','approved','rejected','applied','reverted','stale')),
        CONSTRAINT ck_cleaning_proposals_original_value_valid CHECK (json_valid(original_value)),
        CONSTRAINT ck_cleaning_proposals_proposed_value_valid CHECK (json_valid(proposed_value)),
        CONSTRAINT ck_cleaning_proposals_applied_rules_json_valid CHECK (json_valid(applied_rules_json)),
        CONSTRAINT fk_cleaning_proposals_run_id_cleaning_runs FOREIGN KEY (run_id)
            REFERENCES cleaning_runs (id) ON DELETE CASCADE,
        CONSTRAINT fk_cleaning_proposals_source_file_id_source_files FOREIGN KEY (source_file_id)
            REFERENCES source_files (id),
        CONSTRAINT fk_cleaning_proposals_worksheet_id_worksheets FOREIGN KEY (worksheet_id)
            REFERENCES worksheets (id) ON DELETE CASCADE,
        CONSTRAINT fk_cleaning_proposals_record_uid_records FOREIGN KEY (record_uid)
            REFERENCES records (uid) ON DELETE CASCADE,
        CONSTRAINT fk_cleaning_proposals_operation_id_operations FOREIGN KEY (operation_id)
            REFERENCES operations (id)
    )""",
    "CREATE INDEX ix_cleaning_proposals_run_id_seq ON cleaning_proposals (run_id, seq)",
    "CREATE INDEX ix_cleaning_proposals_run_id_status ON cleaning_proposals (run_id, status)",
    "CREATE INDEX ix_cleaning_proposals_record_uid ON cleaning_proposals (record_uid)",
    "CREATE INDEX ix_cleaning_proposals_operation_id ON cleaning_proposals (operation_id)",
]

TABLES = (
    "cleaning_proposals",
    "cleaning_runs",
    "cleaning_rules",
    "cleaning_profiles",
    "validation_issues",
    "validation_runs",
    "validation_rules",
    "validation_profiles",
    "column_mappings",
    "canonical_fields",
)


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE {table}")
