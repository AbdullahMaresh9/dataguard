"""workspace.db Phase 3: source files, import history, versions, working copies, manifests,
worksheets, columns, records (+ FTS5 index), operations, operation items, save journal.

Revision ID: w0002
Revises: w0001
Create Date: 2026-12-01

Notes
* ``records.rid`` is an explicit INTEGER PRIMARY KEY: the external-content FTS5 index needs a rowid
  that VACUUM cannot renumber; ``records.uid`` (ULID) stays the stable record identifier (UNIQUE).
* ``save_journal`` ↔ ``workbook_versions`` reference each other; SQLite checks foreign keys per
  statement, so both are declared inline.
* audit_logs keeps plain id columns (no FK added): rebuilding an append-only, hash-chained table
  is riskier than the benefit, and referenced rows are never deleted (soft removal only).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "w0002"
down_revision: str | None = "w0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TRIGGERS = (
    # FTS5 external-content index kept in sync with records.search_text.
    "CREATE TRIGGER trg_records_fts_insert AFTER INSERT ON records BEGIN "
    "INSERT INTO records_fts(rowid, search_text) VALUES (new.rid, new.search_text); END",
    "CREATE TRIGGER trg_records_fts_delete AFTER DELETE ON records BEGIN "
    "INSERT INTO records_fts(records_fts, rowid, search_text) VALUES ('delete', old.rid, old.search_text); END",
    "CREATE TRIGGER trg_records_fts_update AFTER UPDATE OF search_text ON records BEGIN "
    "INSERT INTO records_fts(records_fts, rowid, search_text) VALUES ('delete', old.rid, old.search_text); "
    "INSERT INTO records_fts(rowid, search_text) VALUES (new.rid, new.search_text); END",
    # DATABASE.md §4.1: the working copy points at versions of its own file only.
    "CREATE TRIGGER trg_working_copies_same_file_insert BEFORE INSERT ON working_copies "
    "WHEN (SELECT source_file_id FROM workbook_versions WHERE id = NEW.current_version_id) IS NOT NEW.source_file_id "
    "OR (SELECT source_file_id FROM workbook_versions WHERE id = NEW.base_version_id) IS NOT NEW.source_file_id "
    "BEGIN SELECT RAISE(ABORT, 'working copy must reference versions of its own file'); END",
    "CREATE TRIGGER trg_working_copies_same_file_update BEFORE UPDATE ON working_copies "
    "WHEN (SELECT source_file_id FROM workbook_versions WHERE id = NEW.current_version_id) IS NOT NEW.source_file_id "
    "OR (SELECT source_file_id FROM workbook_versions WHERE id = NEW.base_version_id) IS NOT NEW.source_file_id "
    "BEGIN SELECT RAISE(ABORT, 'working copy must reference versions of its own file'); END",
    # ADR-036: records are never re-positioned.
    "CREATE TRIGGER trg_records_fixed_position BEFORE UPDATE OF worksheet_id, origin_row ON records "
    "BEGIN SELECT RAISE(ABORT, 'record position is immutable'); END",
)
_TRIGGER_NAMES = (
    "trg_records_fts_insert",
    "trg_records_fts_delete",
    "trg_records_fts_update",
    "trg_working_copies_same_file_insert",
    "trg_working_copies_same_file_update",
    "trg_records_fixed_position",
)


def upgrade() -> None:
    op.create_table(
        "source_files",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("original_filename", sa.String(), nullable=False),
        sa.Column("format", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("original_mtime", sa.String(), nullable=True),
        sa.Column("vault_relpath", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("compatibility", sa.String(), nullable=True),
        sa.Column("risk_summary_json", sa.String(), nullable=True),
        sa.Column("csv_dialect_json", sa.String(), nullable=True),
        sa.Column("error_json", sa.String(), nullable=True),
        sa.Column("replaced_by_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("removed_at", sa.String(), nullable=True),
        sa.CheckConstraint(
            "compatibility IS NULL OR compatibility IN ('full','limited','read_only','blocked')",
            name=op.f("ck_source_files_compatibility"),
        ),
        sa.CheckConstraint("format IN ('xlsx','xlsm','csv','xls')", name=op.f("ck_source_files_format")),
        sa.CheckConstraint(
            "status IN ('new','analyzing','analyzed','has_issues','processed','failed','removed')",
            name=op.f("ck_source_files_status"),
        ),
        sa.CheckConstraint(
            "csv_dialect_json IS NULL OR json_valid(csv_dialect_json)",
            name=op.f("ck_source_files_csv_dialect_json_valid"),
        ),
        sa.CheckConstraint(
            "error_json IS NULL OR json_valid(error_json)", name=op.f("ck_source_files_error_json_valid")
        ),
        sa.CheckConstraint("length(sha256) = 64", name=op.f("ck_source_files_sha256_length")),
        sa.CheckConstraint(
            "risk_summary_json IS NULL OR json_valid(risk_summary_json)",
            name=op.f("ck_source_files_risk_summary_json_valid"),
        ),
        sa.CheckConstraint("size_bytes >= 0", name=op.f("ck_source_files_size_non_negative")),
        sa.ForeignKeyConstraint(
            ["replaced_by_id"], ["source_files.id"], name=op.f("fk_source_files_replaced_by_id_source_files")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_files")),
    )
    op.create_index("ix_source_files_status", "source_files", ["status"], unique=False)
    op.create_index(
        "ux_source_files_sha_active",
        "source_files",
        ["sha256"],
        unique=True,
        sqlite_where=sa.text("removed_at IS NULL"),
    )
    op.create_table(
        "import_history",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("source_file_id", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("detail_json", sa.String(), nullable=True),
        sa.Column("at", sa.String(), nullable=False),
        sa.CheckConstraint(
            "action IN ('import','replace','remove','reinspect','duplicate_detected')",
            name=op.f("ck_import_history_action"),
        ),
        sa.CheckConstraint(
            "detail_json IS NULL OR json_valid(detail_json)", name=op.f("ck_import_history_detail_json_valid")
        ),
        sa.ForeignKeyConstraint(
            ["source_file_id"],
            ["source_files.id"],
            name=op.f("fk_import_history_source_file_id_source_files"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_history")),
    )
    op.create_index(
        "ix_import_history_source_file_id_at", "import_history", ["source_file_id", "at"], unique=False
    )
    op.create_table(
        "save_journal",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("source_file_id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("base_version_id", sa.String(), nullable=False),
        sa.Column("staged_relpath", sa.String(), nullable=True),
        sa.Column("target_relpath", sa.String(), nullable=True),
        sa.Column("expected_sha256", sa.String(), nullable=True),
        sa.Column("new_version_id", sa.String(), nullable=True),
        sa.Column("error_json", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.CheckConstraint("kind IN ('save','restore_original')", name=op.f("ck_save_journal_kind")),
        sa.CheckConstraint(
            "state IN ('writing','verified','committed','aborted')", name=op.f("ck_save_journal_state")
        ),
        sa.CheckConstraint(
            "error_json IS NULL OR json_valid(error_json)", name=op.f("ck_save_journal_error_json_valid")
        ),
        sa.ForeignKeyConstraint(
            ["base_version_id"],
            ["workbook_versions.id"],
            name=op.f("fk_save_journal_base_version_id_workbook_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["new_version_id"],
            ["workbook_versions.id"],
            name=op.f("fk_save_journal_new_version_id_workbook_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["source_file_id"], ["source_files.id"], name=op.f("fk_save_journal_source_file_id_source_files")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_save_journal")),
    )
    op.create_index("ix_save_journal_state", "save_journal", ["state"], unique=False)
    op.create_table(
        "worksheets",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("source_file_id", sa.String(), nullable=False),
        sa.Column("sheet_index", sa.Integer(), nullable=False),
        sa.Column("original_name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("part_name", sa.String(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("dimension_ref", sa.String(), nullable=True),
        sa.Column("max_row", sa.Integer(), nullable=False),
        sa.Column("max_col", sa.Integer(), nullable=False),
        sa.Column("header_row", sa.Integer(), nullable=True),
        sa.Column("data_first_row", sa.Integer(), nullable=True),
        sa.Column("data_last_row", sa.Integer(), nullable=True),
        sa.Column("is_rtl", sa.Integer(), nullable=False),
        sa.Column("is_protected", sa.Integer(), nullable=False),
        sa.Column("editable", sa.Integer(), nullable=False),
        sa.Column("not_editable_reason", sa.String(), nullable=True),
        sa.Column("features_json", sa.String(), nullable=False),
        sa.Column("record_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.CheckConstraint("state IN ('visible','hidden','veryHidden')", name=op.f("ck_worksheets_state")),
        sa.CheckConstraint("editable IN (0,1)", name=op.f("ck_worksheets_editable_bool")),
        sa.CheckConstraint("is_protected IN (0,1)", name=op.f("ck_worksheets_is_protected_bool")),
        sa.CheckConstraint("is_rtl IN (0,1)", name=op.f("ck_worksheets_is_rtl_bool")),
        sa.CheckConstraint("json_valid(features_json)", name=op.f("ck_worksheets_features_json_valid")),
        sa.ForeignKeyConstraint(
            ["source_file_id"], ["source_files.id"], name=op.f("fk_worksheets_source_file_id_source_files")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_worksheets")),
        sa.UniqueConstraint(
            "source_file_id", "original_name", name=op.f("uq_worksheets_source_file_id_original_name")
        ),
        sa.UniqueConstraint(
            "source_file_id", "sheet_index", name=op.f("uq_worksheets_source_file_id_sheet_index")
        ),
    )
    op.create_table(
        "operations",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("op_type", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("destructive", sa.Integer(), nullable=False),
        sa.Column("approval", sa.String(), nullable=False),
        sa.Column("approved_by", sa.String(), nullable=True),
        sa.Column("approved_at", sa.String(), nullable=True),
        sa.Column("confirmation_token_hash", sa.String(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("source_context_json", sa.String(), nullable=True),
        sa.Column("reverts_op_id", sa.String(), nullable=True),
        sa.Column("save_id", sa.String(), nullable=True),
        sa.Column("idempotency_key", sa.String(), nullable=True),
        sa.Column("validation_result_json", sa.String(), nullable=True),
        sa.Column("error_json", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("applied_at", sa.String(), nullable=True),
        sa.Column("committed_at", sa.String(), nullable=True),
        sa.CheckConstraint(
            "approval IN ('not_required','pending','approved','rejected')",
            name=op.f("ck_operations_approval"),
        ),
        sa.CheckConstraint(
            "op_type IN ('cell_set','merge_fields','cleaning_apply','reconcile_apply','keep_both','mark_ignored','choose_primary','compensation','restore_original')",
            name=op.f("ck_operations_op_type"),
        ),
        sa.CheckConstraint(
            "status IN ('draft','previewed','applied','committing','committed','failed','reverted','rolled_back','rejected')",
            name=op.f("ck_operations_status"),
        ),
        sa.CheckConstraint("destructive IN (0,1)", name=op.f("ck_operations_destructive_bool")),
        sa.CheckConstraint(
            "error_json IS NULL OR json_valid(error_json)", name=op.f("ck_operations_error_json_valid")
        ),
        sa.CheckConstraint(
            "source_context_json IS NULL OR json_valid(source_context_json)",
            name=op.f("ck_operations_source_context_json_valid"),
        ),
        sa.CheckConstraint(
            "validation_result_json IS NULL OR json_valid(validation_result_json)",
            name=op.f("ck_operations_validation_result_json_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["reverts_op_id"], ["operations.id"], name=op.f("fk_operations_reverts_op_id_operations")
        ),
        sa.ForeignKeyConstraint(
            ["save_id"], ["save_journal.id"], name=op.f("fk_operations_save_id_save_journal")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operations")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_operations_idempotency_key")),
        sa.UniqueConstraint("seq", name=op.f("uq_operations_seq")),
    )
    op.create_index("ix_operations_save_id", "operations", ["save_id"], unique=False)
    op.create_index("ix_operations_status", "operations", ["status"], unique=False)
    op.create_table(
        "records",
        sa.Column("rid", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("uid", sa.String(), nullable=False),
        sa.Column("worksheet_id", sa.String(), nullable=False),
        sa.Column("origin_row", sa.Integer(), nullable=False),
        sa.Column("current_row", sa.Integer(), nullable=False),
        sa.Column("original_values", sa.String(), nullable=False),
        sa.Column("current_values", sa.String(), nullable=False),
        sa.Column("origin_row_hash", sa.String(), nullable=False),
        sa.Column("search_text", sa.String(), nullable=False),
        sa.CheckConstraint("current_row = origin_row", name=op.f("ck_records_row_fixed")),
        sa.CheckConstraint("json_valid(current_values)", name=op.f("ck_records_current_values_valid")),
        sa.CheckConstraint("json_valid(original_values)", name=op.f("ck_records_original_values_valid")),
        sa.ForeignKeyConstraint(
            ["worksheet_id"], ["worksheets.id"], name=op.f("fk_records_worksheet_id_worksheets")
        ),
        sa.PrimaryKeyConstraint("rid", name=op.f("pk_records")),
        sa.UniqueConstraint("uid", name=op.f("uq_records_uid")),
        sa.UniqueConstraint("worksheet_id", "origin_row", name=op.f("uq_records_worksheet_id_origin_row")),
    )
    op.create_table(
        "workbook_versions",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("source_file_id", sa.String(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("parent_version_id", sa.String(), nullable=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("relpath", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("verification_status", sa.String(), nullable=False),
        sa.Column("verification_report_json", sa.String(), nullable=True),
        sa.Column("save_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("purged_at", sa.String(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('initial_copy','committed','restored_original')", name=op.f("ck_workbook_versions_kind")
        ),
        sa.CheckConstraint(
            "verification_status IN ('passed','failed','not_applicable')",
            name=op.f("ck_workbook_versions_verification_status"),
        ),
        sa.CheckConstraint(
            "verification_report_json IS NULL OR json_valid(verification_report_json)",
            name=op.f("ck_workbook_versions_verification_report_json_valid"),
        ),
        sa.CheckConstraint("version_no >= 1", name=op.f("ck_workbook_versions_version_no_positive")),
        sa.ForeignKeyConstraint(
            ["parent_version_id"],
            ["workbook_versions.id"],
            name=op.f("fk_workbook_versions_parent_version_id_workbook_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["save_id"], ["save_journal.id"], name=op.f("fk_workbook_versions_save_id_save_journal")
        ),
        sa.ForeignKeyConstraint(
            ["source_file_id"],
            ["source_files.id"],
            name=op.f("fk_workbook_versions_source_file_id_source_files"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workbook_versions")),
        sa.UniqueConstraint("relpath", name=op.f("uq_workbook_versions_relpath")),
        sa.UniqueConstraint(
            "source_file_id", "version_no", name=op.f("uq_workbook_versions_source_file_id_version_no")
        ),
    )
    op.create_table(
        "worksheet_columns",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("worksheet_id", sa.String(), nullable=False),
        sa.Column("col_index", sa.Integer(), nullable=False),
        sa.Column("col_letter", sa.String(), nullable=False),
        sa.Column("header_text", sa.String(), nullable=True),
        sa.Column("header_normalized", sa.String(), nullable=True),
        sa.Column("inferred_type", sa.String(), nullable=True),
        sa.Column("stats_json", sa.String(), nullable=True),
        sa.Column("is_hidden", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "inferred_type IS NULL OR inferred_type IN ('text','number','date','bool','identifier','phone','email','mixed','empty')",
            name=op.f("ck_worksheet_columns_inferred_type"),
        ),
        sa.CheckConstraint(
            "stats_json IS NULL OR json_valid(stats_json)", name=op.f("ck_worksheet_columns_stats_json_valid")
        ),
        sa.ForeignKeyConstraint(
            ["worksheet_id"], ["worksheets.id"], name=op.f("fk_worksheet_columns_worksheet_id_worksheets")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_worksheet_columns")),
        sa.UniqueConstraint(
            "worksheet_id", "col_index", name=op.f("uq_worksheet_columns_worksheet_id_col_index")
        ),
    )
    op.create_table(
        "operation_items",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("operation_id", sa.String(), nullable=False),
        sa.Column("item_seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("source_file_id", sa.String(), nullable=False),
        sa.Column("worksheet_id", sa.String(), nullable=False),
        sa.Column("record_uid", sa.String(), nullable=False),
        sa.Column("col_index", sa.Integer(), nullable=False),
        sa.Column("location_json", sa.String(), nullable=False),
        sa.Column("old_value", sa.String(), nullable=False),
        sa.Column("new_value", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.CheckConstraint("kind IN ('cell_set')", name=op.f("ck_operation_items_kind")),
        sa.CheckConstraint(
            "status IN ('pending','applied','committed','reverted','failed')",
            name=op.f("ck_operation_items_status"),
        ),
        sa.CheckConstraint("json_valid(location_json)", name=op.f("ck_operation_items_location_json_valid")),
        sa.CheckConstraint("json_valid(new_value)", name=op.f("ck_operation_items_new_value_valid")),
        sa.CheckConstraint("json_valid(old_value)", name=op.f("ck_operation_items_old_value_valid")),
        sa.ForeignKeyConstraint(
            ["operation_id"], ["operations.id"], name=op.f("fk_operation_items_operation_id_operations")
        ),
        sa.ForeignKeyConstraint(
            ["record_uid"], ["records.uid"], name=op.f("fk_operation_items_record_uid_records")
        ),
        sa.ForeignKeyConstraint(
            ["source_file_id"],
            ["source_files.id"],
            name=op.f("fk_operation_items_source_file_id_source_files"),
        ),
        sa.ForeignKeyConstraint(
            ["worksheet_id"], ["worksheets.id"], name=op.f("fk_operation_items_worksheet_id_worksheets")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operation_items")),
        sa.UniqueConstraint(
            "operation_id", "item_seq", name=op.f("uq_operation_items_operation_id_item_seq")
        ),
    )
    op.create_index("ix_operation_items_record_uid", "operation_items", ["record_uid"], unique=False)
    op.create_index(
        "ix_operation_items_source_file_id_status",
        "operation_items",
        ["source_file_id", "status"],
        unique=False,
    )
    op.create_table(
        "workbook_manifests",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("version_id", sa.String(), nullable=False),
        sa.Column("relpath", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("generator_version", sa.String(), nullable=False),
        sa.Column("summary_json", sa.String(), nullable=False),
        sa.CheckConstraint("json_valid(summary_json)", name=op.f("ck_workbook_manifests_summary_json_valid")),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["workbook_versions.id"],
            name=op.f("fk_workbook_manifests_version_id_workbook_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workbook_manifests")),
        sa.UniqueConstraint("version_id", name=op.f("uq_workbook_manifests_version_id")),
    )
    op.create_table(
        "working_copies",
        sa.Column("source_file_id", sa.String(), nullable=False),
        sa.Column("current_version_id", sa.String(), nullable=False),
        sa.Column("base_version_id", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["base_version_id"],
            ["workbook_versions.id"],
            name=op.f("fk_working_copies_base_version_id_workbook_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["current_version_id"],
            ["workbook_versions.id"],
            name=op.f("fk_working_copies_current_version_id_workbook_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["source_file_id"],
            ["source_files.id"],
            name=op.f("fk_working_copies_source_file_id_source_files"),
        ),
        sa.PrimaryKeyConstraint("source_file_id", name=op.f("pk_working_copies")),
    )
    op.execute(
        "CREATE VIRTUAL TABLE records_fts USING fts5(search_text, content='records', content_rowid='rid', "
        "tokenize='unicode61 remove_diacritics 2')"
    )
    for ddl in _TRIGGERS:
        op.execute(ddl)


def downgrade() -> None:
    for name in _TRIGGER_NAMES:
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    op.execute("DROP TABLE IF EXISTS records_fts")
    op.drop_table("working_copies")
    op.drop_table("workbook_manifests")
    op.drop_index("ix_operation_items_source_file_id_status", table_name="operation_items")
    op.drop_index("ix_operation_items_record_uid", table_name="operation_items")
    op.drop_table("operation_items")
    op.drop_table("worksheet_columns")
    op.drop_table("workbook_versions")
    op.drop_table("records")
    op.drop_index("ix_operations_status", table_name="operations")
    op.drop_index("ix_operations_save_id", table_name="operations")
    op.drop_table("operations")
    op.drop_table("worksheets")
    op.drop_index("ix_save_journal_state", table_name="save_journal")
    op.drop_table("save_journal")
    op.drop_index("ix_import_history_source_file_id_at", table_name="import_history")
    op.drop_table("import_history")
    op.drop_index(
        "ux_source_files_sha_active", table_name="source_files", sqlite_where=sa.text("removed_at IS NULL")
    )
    op.drop_index("ix_source_files_status", table_name="source_files")
    op.drop_table("source_files")
