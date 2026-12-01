"""workspace.db Phase 6: matching profiles, rules, runs, groups and candidates (DATABASE.md §4.5).

Revision ID: w0005
Revises: w0004
Create Date: 2026-12-01

Deviations from DATABASE.md (documented there):
* Columns are ``(worksheet, col_index)`` pairs (``source_col`` / ``target_col``) like the Phase 5
  tables, not ``worksheet_columns`` ids.
* Profiles have ``description`` and ``archived`` (a profile with runs is archived, not deleted).
* Rules have ``params_json`` (numeric tolerance) and ``order_index``.
* Groups and candidates have ``seq`` (keyset paging), counts per side, ``status_reason`` and
  ``decided_at``; candidates keep the row numbers of both sides.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "w0005"
down_revision: str | None = "w0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COMPARATORS = (
    "'exact','normalized_exact','ratio','token_sort','token_set','partial',"
    "'numeric_tolerance','date_equal','identifier'"
)
CLASSES = "'exact','high','medium','low','none','conflicting'"
RUN_STATUSES = "'queued','running','completed','failed','cancelled','superseded'"

DDL = [
    """CREATE TABLE matching_profiles (
        id VARCHAR NOT NULL,
        name VARCHAR NOT NULL,
        description VARCHAR,
        purpose VARCHAR NOT NULL,
        source_worksheet_id VARCHAR NOT NULL,
        target_worksheet_id VARCHAR,
        thresholds_json VARCHAR NOT NULL,
        blocking_json VARCHAR NOT NULL,
        missing_value_policy VARCHAR NOT NULL,
        archived INTEGER NOT NULL DEFAULT 0,
        version INTEGER NOT NULL,
        updated_at VARCHAR NOT NULL,
        CONSTRAINT pk_matching_profiles PRIMARY KEY (id),
        CONSTRAINT uq_matching_profiles_name UNIQUE (name),
        CONSTRAINT ck_matching_profiles_purpose CHECK (purpose IN ('match','duplicates','reconcile')),
        CONSTRAINT ck_matching_profiles_missing_value_policy CHECK (missing_value_policy IN ('skip','penalize')),
        CONSTRAINT ck_matching_profiles_archived_bool CHECK (archived IN (0,1)),
        CONSTRAINT ck_matching_profiles_thresholds_json_valid CHECK (json_valid(thresholds_json)),
        CONSTRAINT ck_matching_profiles_blocking_json_valid CHECK (json_valid(blocking_json)),
        CONSTRAINT fk_matching_profiles_source_worksheet_id_worksheets FOREIGN KEY (source_worksheet_id)
            REFERENCES worksheets (id) ON DELETE CASCADE,
        CONSTRAINT fk_matching_profiles_target_worksheet_id_worksheets FOREIGN KEY (target_worksheet_id)
            REFERENCES worksheets (id) ON DELETE CASCADE
    )""",
    f"""CREATE TABLE matching_rules (
        id VARCHAR NOT NULL,
        profile_id VARCHAR NOT NULL,
        source_col INTEGER NOT NULL,
        target_col INTEGER NOT NULL,
        role VARCHAR NOT NULL,
        comparator VARCHAR NOT NULL,
        weight FLOAT NOT NULL,
        required INTEGER NOT NULL,
        field_threshold FLOAT,
        normalization_json VARCHAR NOT NULL,
        missing_policy VARCHAR,
        conflict_policy VARCHAR NOT NULL,
        params_json VARCHAR NOT NULL,
        order_index INTEGER NOT NULL,
        CONSTRAINT pk_matching_rules PRIMARY KEY (id),
        CONSTRAINT uq_matching_rules_profile_id_source_col UNIQUE (profile_id, source_col),
        CONSTRAINT ck_matching_rules_role CHECK (role IN ('primary','secondary','excluded')),
        CONSTRAINT ck_matching_rules_comparator CHECK (comparator IN ({COMPARATORS})),
        CONSTRAINT ck_matching_rules_weight CHECK (weight >= 0),
        CONSTRAINT ck_matching_rules_required_bool CHECK (required IN (0,1)),
        CONSTRAINT ck_matching_rules_field_threshold CHECK (field_threshold IS NULL
            OR field_threshold BETWEEN 0 AND 100),
        CONSTRAINT ck_matching_rules_missing_policy CHECK (missing_policy IS NULL
            OR missing_policy IN ('skip','penalize')),
        CONSTRAINT ck_matching_rules_conflict_policy CHECK (conflict_policy IN ('none','conflict_if_different')),
        CONSTRAINT ck_matching_rules_cols CHECK (source_col BETWEEN 1 AND 16384 AND target_col BETWEEN 1 AND 16384),
        CONSTRAINT ck_matching_rules_normalization_json_valid CHECK (json_valid(normalization_json)),
        CONSTRAINT ck_matching_rules_params_json_valid CHECK (json_valid(params_json)),
        CONSTRAINT fk_matching_rules_profile_id_matching_profiles FOREIGN KEY (profile_id)
            REFERENCES matching_profiles (id) ON DELETE CASCADE
    )""",
    f"""CREATE TABLE matching_runs (
        id VARCHAR NOT NULL,
        profile_id VARCHAR,
        profile_snapshot_json VARCHAR NOT NULL,
        job_id VARCHAR,
        status VARCHAR NOT NULL,
        stats_json VARCHAR NOT NULL,
        started_at VARCHAR NOT NULL,
        finished_at VARCHAR,
        CONSTRAINT pk_matching_runs PRIMARY KEY (id),
        CONSTRAINT ck_matching_runs_status CHECK (status IN ({RUN_STATUSES})),
        CONSTRAINT ck_matching_runs_profile_snapshot_json_valid CHECK (json_valid(profile_snapshot_json)),
        CONSTRAINT ck_matching_runs_stats_json_valid CHECK (json_valid(stats_json)),
        CONSTRAINT fk_matching_runs_profile_id_matching_profiles FOREIGN KEY (profile_id)
            REFERENCES matching_profiles (id) ON DELETE SET NULL
    )""",
    "CREATE INDEX ix_matching_runs_profile_id ON matching_runs (profile_id)",
    f"""CREATE TABLE match_groups (
        id VARCHAR NOT NULL,
        run_id VARCHAR NOT NULL,
        seq INTEGER NOT NULL,
        group_type VARCHAR NOT NULL,
        classification VARCHAR NOT NULL,
        max_score FLOAT NOT NULL,
        min_pair_score FLOAT NOT NULL,
        left_count INTEGER NOT NULL,
        right_count INTEGER NOT NULL,
        candidate_count INTEGER NOT NULL,
        cohesion_flag VARCHAR,
        status VARCHAR NOT NULL,
        status_reason VARCHAR,
        decided_at VARCHAR,
        decision_op_id VARCHAR,
        CONSTRAINT pk_match_groups PRIMARY KEY (id),
        CONSTRAINT ck_match_groups_group_type CHECK (group_type IN
            ('pair','one_to_many','many_to_one','many_to_many','duplicate_cluster')),
        CONSTRAINT ck_match_groups_classification CHECK (classification IN ({CLASSES})),
        CONSTRAINT ck_match_groups_cohesion_flag CHECK (cohesion_flag IS NULL OR cohesion_flag IN ('ok','low_cohesion')),
        CONSTRAINT ck_match_groups_status CHECK (status IN ('open','kept_both','resolved','ignored','split')),
        CONSTRAINT fk_match_groups_run_id_matching_runs FOREIGN KEY (run_id)
            REFERENCES matching_runs (id) ON DELETE CASCADE,
        CONSTRAINT fk_match_groups_decision_op_id_operations FOREIGN KEY (decision_op_id)
            REFERENCES operations (id)
    )""",
    "CREATE INDEX ix_match_groups_run_id_seq ON match_groups (run_id, seq)",
    "CREATE INDEX ix_match_groups_run_id_classification ON match_groups (run_id, classification)",
    f"""CREATE TABLE match_candidates (
        id VARCHAR NOT NULL,
        run_id VARCHAR NOT NULL,
        group_id VARCHAR NOT NULL,
        seq INTEGER NOT NULL,
        left_record_uid VARCHAR NOT NULL,
        right_record_uid VARCHAR NOT NULL,
        left_row INTEGER NOT NULL,
        right_row INTEGER NOT NULL,
        score FLOAT NOT NULL,
        coverage FLOAT NOT NULL,
        classification VARCHAR NOT NULL,
        reasons_json VARCHAR NOT NULL,
        flags_json VARCHAR,
        status VARCHAR NOT NULL,
        status_reason VARCHAR,
        decided_at VARCHAR,
        CONSTRAINT pk_match_candidates PRIMARY KEY (id),
        CONSTRAINT uq_match_candidates_run_id_left_record_uid_right_record_uid
            UNIQUE (run_id, left_record_uid, right_record_uid),
        CONSTRAINT ck_match_candidates_distinct CHECK (left_record_uid <> right_record_uid),
        CONSTRAINT ck_match_candidates_score CHECK (score BETWEEN 0 AND 100),
        CONSTRAINT ck_match_candidates_coverage CHECK (coverage BETWEEN 0 AND 1),
        CONSTRAINT ck_match_candidates_classification CHECK (classification IN ({CLASSES})),
        CONSTRAINT ck_match_candidates_status CHECK (status IN ('candidate','confirmed','rejected')),
        CONSTRAINT ck_match_candidates_reasons_json_valid CHECK (json_valid(reasons_json)),
        CONSTRAINT ck_match_candidates_flags_json_valid CHECK (flags_json IS NULL OR json_valid(flags_json)),
        CONSTRAINT fk_match_candidates_run_id_matching_runs FOREIGN KEY (run_id)
            REFERENCES matching_runs (id) ON DELETE CASCADE,
        CONSTRAINT fk_match_candidates_group_id_match_groups FOREIGN KEY (group_id)
            REFERENCES match_groups (id) ON DELETE CASCADE,
        CONSTRAINT fk_match_candidates_left_record_uid_records FOREIGN KEY (left_record_uid)
            REFERENCES records (uid) ON DELETE CASCADE,
        CONSTRAINT fk_match_candidates_right_record_uid_records FOREIGN KEY (right_record_uid)
            REFERENCES records (uid) ON DELETE CASCADE
    )""",
    "CREATE INDEX ix_match_candidates_group_id_seq ON match_candidates (group_id, seq)",
    "CREATE INDEX ix_match_candidates_run_id_classification ON match_candidates (run_id, classification)",
    "CREATE INDEX ix_match_candidates_left_record_uid ON match_candidates (left_record_uid)",
    "CREATE INDEX ix_match_candidates_right_record_uid ON match_candidates (right_record_uid)",
]

TABLES = ("match_candidates", "match_groups", "matching_runs", "matching_rules", "matching_profiles")


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE {table}")
