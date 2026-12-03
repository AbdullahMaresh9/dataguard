"""workspace.db — files, versions, manifests, worksheets, records, operations, save journal
(DATABASE.md §4.1, §4.2, §4.6; created by migrations w0002 and w0003)."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.models.base import enum_check, json_check
from app.infrastructure.database.models.workspace import WorkspaceBase

FILE_FORMATS = ("xlsx", "xlsm", "csv", "xls")
FILE_STATUSES = ("new", "analyzing", "analyzed", "has_issues", "processed", "failed", "removed")
COMPATIBILITY = ("full", "limited", "read_only", "blocked")
IMPORT_ACTIONS = ("import", "replace", "remove", "reinspect", "duplicate_detected")
VERSION_KINDS = ("initial_copy", "committed", "restored_original")
VERIFICATION = ("passed", "failed", "not_applicable")
SHEET_STATES = ("visible", "hidden", "veryHidden")
COLUMN_TYPES = ("text", "number", "date", "bool", "identifier", "phone", "email", "mixed", "empty")
OP_TYPES = (
    "cell_set",
    "merge_fields",
    "cleaning_apply",
    "reconcile_apply",
    "keep_both",
    "mark_ignored",
    "choose_primary",
    "compensation",
    "restore_original",
)
OP_STATUSES = (
    "draft",
    "previewed",
    "applied",
    "committing",
    "committed",
    "failed",
    "reverted",
    "rolled_back",
    "rejected",
)
APPROVALS = ("not_required", "pending", "approved", "rejected")
ITEM_STATUSES = ("pending", "applied", "committed", "reverted", "failed")
SAVE_KINDS = ("save", "restore_original")
SAVE_STATES = ("writing", "verified", "committed", "aborted")


class SourceFileRow(WorkspaceBase):
    __tablename__ = "source_files"
    __table_args__ = (
        enum_check("format", FILE_FORMATS, "format"),
        enum_check("status", FILE_STATUSES, "status"),
        CheckConstraint(
            "compatibility IS NULL OR compatibility IN ('full','limited','read_only','blocked')",
            name="compatibility",
        ),
        CheckConstraint("length(sha256) = 64", name="sha256_length"),
        CheckConstraint("size_bytes >= 0", name="size_non_negative"),
        json_check("risk_summary_json", "risk_summary_json_valid", nullable=True),
        json_check("csv_dialect_json", "csv_dialect_json_valid", nullable=True),
        json_check("error_json", "error_json_valid", nullable=True),
        Index("ix_source_files_status", "status"),
        Index("ux_source_files_sha_active", "sha256", unique=True, sqlite_where=text("removed_at IS NULL")),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    original_filename: Mapped[str] = mapped_column(String, nullable=False)
    format: Mapped[str] = mapped_column(String, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    original_mtime: Mapped[str | None] = mapped_column(String, nullable=True)
    vault_relpath: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    compatibility: Mapped[str | None] = mapped_column(String, nullable=True)
    risk_summary_json: Mapped[str | None] = mapped_column(String, nullable=True)
    csv_dialect_json: Mapped[str | None] = mapped_column(String, nullable=True)
    error_json: Mapped[str | None] = mapped_column(String, nullable=True)
    replaced_by_id: Mapped[str | None] = mapped_column(ForeignKey("source_files.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    removed_at: Mapped[str | None] = mapped_column(String, nullable=True)


class ImportHistoryRow(WorkspaceBase):
    __tablename__ = "import_history"
    __table_args__ = (
        enum_check("action", IMPORT_ACTIONS, "action"),
        json_check("detail_json", "detail_json_valid", nullable=True),
        Index("ix_import_history_source_file_id_at", "source_file_id", "at"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source_file_id: Mapped[str] = mapped_column(ForeignKey("source_files.id"), nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    detail_json: Mapped[str | None] = mapped_column(String, nullable=True)
    at: Mapped[str] = mapped_column(String, nullable=False)


class SaveJournalRow(WorkspaceBase):
    __tablename__ = "save_journal"
    __table_args__ = (
        enum_check("kind", SAVE_KINDS, "kind"),
        enum_check("state", SAVE_STATES, "state"),
        json_check("error_json", "error_json_valid", nullable=True),
        Index("ix_save_journal_state", "state"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source_file_id: Mapped[str] = mapped_column(ForeignKey("source_files.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False)
    base_version_id: Mapped[str] = mapped_column(
        ForeignKey("workbook_versions.id", use_alter=True), nullable=False
    )
    staged_relpath: Mapped[str | None] = mapped_column(String, nullable=True)
    target_relpath: Mapped[str | None] = mapped_column(String, nullable=True)
    expected_sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    new_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("workbook_versions.id", use_alter=True), nullable=True
    )
    error_json: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class WorkbookVersionRow(WorkspaceBase):
    __tablename__ = "workbook_versions"
    __table_args__ = (
        enum_check("kind", VERSION_KINDS, "kind"),
        enum_check("verification_status", VERIFICATION, "verification_status"),
        json_check("verification_report_json", "verification_report_json_valid", nullable=True),
        CheckConstraint("version_no >= 1", name="version_no_positive"),
        UniqueConstraint("source_file_id", "version_no"),
        UniqueConstraint("relpath"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source_file_id: Mapped[str] = mapped_column(ForeignKey("source_files.id"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[str | None] = mapped_column(ForeignKey("workbook_versions.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    relpath: Mapped[str] = mapped_column(String, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    verification_status: Mapped[str] = mapped_column(String, nullable=False)
    verification_report_json: Mapped[str | None] = mapped_column(String, nullable=True)
    save_id: Mapped[str | None] = mapped_column(ForeignKey("save_journal.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    purged_at: Mapped[str | None] = mapped_column(String, nullable=True)


class WorkingCopyRow(WorkspaceBase):
    __tablename__ = "working_copies"

    source_file_id: Mapped[str] = mapped_column(ForeignKey("source_files.id"), primary_key=True)
    current_version_id: Mapped[str] = mapped_column(ForeignKey("workbook_versions.id"), nullable=False)
    base_version_id: Mapped[str] = mapped_column(ForeignKey("workbook_versions.id"), nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class WorkbookManifestRow(WorkspaceBase):
    __tablename__ = "workbook_manifests"
    __table_args__ = (json_check("summary_json", "summary_json_valid"), UniqueConstraint("version_id"))

    id: Mapped[str] = mapped_column(String, primary_key=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("workbook_versions.id"), nullable=False)
    relpath: Mapped[str] = mapped_column(String, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    generator_version: Mapped[str] = mapped_column(String, nullable=False)
    summary_json: Mapped[str] = mapped_column(String, nullable=False)


class WorksheetRow(WorkspaceBase):
    __tablename__ = "worksheets"
    __table_args__ = (
        enum_check("state", SHEET_STATES, "state"),
        CheckConstraint("is_rtl IN (0,1)", name="is_rtl_bool"),
        CheckConstraint("is_protected IN (0,1)", name="is_protected_bool"),
        CheckConstraint("editable IN (0,1)", name="editable_bool"),
        json_check("features_json", "features_json_valid"),
        UniqueConstraint("source_file_id", "sheet_index"),
        UniqueConstraint("source_file_id", "original_name"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source_file_id: Mapped[str] = mapped_column(ForeignKey("source_files.id"), nullable=False)
    sheet_index: Mapped[int] = mapped_column(Integer, nullable=False)
    original_name: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    part_name: Mapped[str | None] = mapped_column(String, nullable=True)
    state: Mapped[str] = mapped_column(String, nullable=False)
    dimension_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    max_row: Mapped[int] = mapped_column(Integer, nullable=False)
    max_col: Mapped[int] = mapped_column(Integer, nullable=False)
    header_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_first_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_last_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_rtl: Mapped[int] = mapped_column(Integer, nullable=False)
    is_protected: Mapped[int] = mapped_column(Integer, nullable=False)
    editable: Mapped[int] = mapped_column(Integer, nullable=False)
    not_editable_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    features_json: Mapped[str] = mapped_column(String, nullable=False)
    record_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))


class WorksheetColumnRow(WorkspaceBase):
    __tablename__ = "worksheet_columns"
    __table_args__ = (
        CheckConstraint(
            "inferred_type IS NULL OR inferred_type IN "
            "('text','number','date','bool','identifier','phone','email','mixed','empty')",
            name="inferred_type",
        ),
        json_check("stats_json", "stats_json_valid", nullable=True),
        UniqueConstraint("worksheet_id", "col_index"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    worksheet_id: Mapped[str] = mapped_column(ForeignKey("worksheets.id"), nullable=False)
    col_index: Mapped[int] = mapped_column(Integer, nullable=False)
    col_letter: Mapped[str] = mapped_column(String, nullable=False)
    header_text: Mapped[str | None] = mapped_column(String, nullable=True)
    header_normalized: Mapped[str | None] = mapped_column(String, nullable=True)
    inferred_type: Mapped[str | None] = mapped_column(String, nullable=True)
    stats_json: Mapped[str | None] = mapped_column(String, nullable=True)
    is_hidden: Mapped[int] = mapped_column(Integer, nullable=False)


class RecordRow(WorkspaceBase):
    __tablename__ = "records"
    __table_args__ = (
        CheckConstraint("current_row = origin_row", name="row_fixed"),  # position in the current version
        json_check("original_values", "original_values_valid"),
        json_check("current_values", "current_values_valid"),
        UniqueConstraint("worksheet_id", "origin_row"),
    )

    # Explicit INTEGER rowid alias so the external-content FTS5 index has a stable key.
    rid: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    uid: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    worksheet_id: Mapped[str] = mapped_column(ForeignKey("worksheets.id"), nullable=False)
    origin_row: Mapped[int] = mapped_column(Integer, nullable=False)
    current_row: Mapped[int] = mapped_column(Integer, nullable=False)
    original_values: Mapped[str] = mapped_column(String, nullable=False)
    current_values: Mapped[str] = mapped_column(String, nullable=False)
    origin_row_hash: Mapped[str] = mapped_column(String, nullable=False)
    search_text: Mapped[str] = mapped_column(String, nullable=False)


class OperationRow(WorkspaceBase):
    __tablename__ = "operations"
    __table_args__ = (
        enum_check("op_type", OP_TYPES, "op_type"),
        enum_check("status", OP_STATUSES, "status"),
        enum_check("approval", APPROVALS, "approval"),
        CheckConstraint("destructive IN (0,1)", name="destructive_bool"),
        json_check("source_context_json", "source_context_json_valid", nullable=True),
        json_check("validation_result_json", "validation_result_json_valid", nullable=True),
        json_check("error_json", "error_json_valid", nullable=True),
        Index("ix_operations_status", "status"),
        Index("ix_operations_save_id", "save_id"),
        CheckConstraint(
            "history_state IS NULL OR history_state IN ('done','undone','dropped')", name="history_state"
        ),
        Index("ix_operations_history_state_seq", "history_state", "seq"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    op_type: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    destructive: Mapped[int] = mapped_column(Integer, nullable=False)
    approval: Mapped[str] = mapped_column(String, nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String, nullable=True)
    approved_at: Mapped[str | None] = mapped_column(String, nullable=True)
    confirmation_token_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    source_context_json: Mapped[str | None] = mapped_column(String, nullable=True)
    reverts_op_id: Mapped[str | None] = mapped_column(ForeignKey("operations.id"), nullable=True)
    save_id: Mapped[str | None] = mapped_column(ForeignKey("save_journal.id"), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String, nullable=True, unique=True)
    validation_result_json: Mapped[str | None] = mapped_column(String, nullable=True)
    error_json: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    applied_at: Mapped[str | None] = mapped_column(String, nullable=True)
    committed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    history_state: Mapped[str | None] = mapped_column(String, nullable=True)  # w0003


class OperationItemRow(WorkspaceBase):
    __tablename__ = "operation_items"
    __table_args__ = (
        CheckConstraint("kind IN ('cell_set')", name="kind"),
        enum_check("status", ITEM_STATUSES, "status"),
        json_check("location_json", "location_json_valid"),
        json_check("old_value", "old_value_valid"),
        json_check("new_value", "new_value_valid"),
        UniqueConstraint("operation_id", "item_seq"),
        Index("ix_operation_items_source_file_id_status", "source_file_id", "status"),
        Index("ix_operation_items_record_uid", "record_uid"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    operation_id: Mapped[str] = mapped_column(ForeignKey("operations.id"), nullable=False)
    item_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    source_file_id: Mapped[str] = mapped_column(ForeignKey("source_files.id"), nullable=False)
    worksheet_id: Mapped[str] = mapped_column(ForeignKey("worksheets.id"), nullable=False)
    record_uid: Mapped[str] = mapped_column(ForeignKey("records.uid"), nullable=False)
    col_index: Mapped[int] = mapped_column(Integer, nullable=False)
    location_json: Mapped[str] = mapped_column(String, nullable=False)
    old_value: Mapped[str] = mapped_column(String, nullable=False)
    new_value: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)


HISTORY_STATES = ("done", "undone", "dropped")


class ViewSnapshotRow(WorkspaceBase):
    """Grid view snapshot (w0003): sort/filter/search frozen into positions (``view_rows``)."""

    __tablename__ = "view_snapshots"
    __table_args__ = (
        json_check("spec_json", "spec_json_valid"),
        CheckConstraint("materialized IN (0,1)", name="materialized_bool"),
        CheckConstraint("row_count >= 0", name="row_count_non_negative"),
        Index("ix_view_snapshots_worksheet_id", "worksheet_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    worksheet_id: Mapped[str] = mapped_column(ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=False)
    spec_json: Mapped[str] = mapped_column(String, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    materialized: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ViewRowRow(WorkspaceBase):
    __tablename__ = "view_rows"
    __table_args__ = (
        Index("ix_view_rows_view_id_rid", "view_id", "rid"),
        {"sqlite_with_rowid": False},
    )

    view_id: Mapped[str] = mapped_column(
        ForeignKey("view_snapshots.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    rid: Mapped[int] = mapped_column(Integer, nullable=False)


STRUCTURE_AXES = ("row", "col")
STRUCTURE_STATUSES = ("applied", "undone", "reverted")


class StructureEditRow(WorkspaceBase):
    """One whole-row/column deletion (w0008, ADR-036 amended)."""

    __tablename__ = "structure_edits"
    __table_args__ = (
        enum_check("axis", STRUCTURE_AXES, "axis"),
        enum_check("status", STRUCTURE_STATUSES, "status"),
        json_check("indexes_json", "indexes_json_valid"),
        json_check("undo_json", "undo_json_valid"),
        json_check("report_json", "report_json_valid"),
        Index("ix_structure_edits_source_file_id", "source_file_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source_file_id: Mapped[str] = mapped_column(
        ForeignKey("source_files.id", ondelete="CASCADE"), nullable=False
    )
    worksheet_id: Mapped[str] = mapped_column(ForeignKey("worksheets.id", ondelete="CASCADE"), nullable=False)
    axis: Mapped[str] = mapped_column(String, nullable=False)
    indexes_json: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    base_version_id: Mapped[str] = mapped_column(String, nullable=False)
    base_relpath: Mapped[str] = mapped_column(String, nullable=False)
    new_version_id: Mapped[str] = mapped_column(String, nullable=False)
    save_id: Mapped[str] = mapped_column(String, nullable=False)
    undo_json: Mapped[str] = mapped_column(String, nullable=False)
    report_json: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    undone_at: Mapped[str | None] = mapped_column(String, nullable=True)
