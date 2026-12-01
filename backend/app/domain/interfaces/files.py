"""Ports for import, inspection and saving (ADR-001). Implemented in ``app.infrastructure``."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.domain.entities.files import (
    FileFormat,
    FileStatus,
    SourceFile,
    VersionInfo,
    Worksheet,
    WorksheetColumn,
)
from app.domain.entities.inspection import (
    FileProbe,
    InspectionResult,
    RowSink,
    SaveArtifact,
    SavePlan,
    SheetInfo,
)
from app.domain.entities.operations import (
    NewOperation,
    NewOperationItem,
    Operation,
    OperationFilter,
    PendingItem,
    RecordView,
)
from app.domain.interfaces.ports import Page, PageRequest


class WorkbookEngine(Protocol):
    def probe(self, path: Path, declared_ext: str) -> FileProbe:
        """Content-based type detection + container safety. Raises UnsupportedFormat/UnsafeArchive/Corrupt."""
        ...

    def inspect(
        self, path: Path, probe: FileProbe, sink: RowSink, *, sheet_name: str
    ) -> InspectionResult: ...

    def write_verified(
        self, base: Path, staged: Path, plan: SavePlan, on_written: Callable[[], None] | None = None
    ) -> SaveArtifact:
        """Write the next version to ``staged`` (new file) and verify it against ``base``.
        Raises PreservationRiskBlockedError / VerificationFailedError; never touches ``base``."""
        ...


@dataclass(frozen=True, slots=True)
class StoredUpload:
    sha256: str
    size: int
    relpath: str


class WorkspaceFiles(Protocol):
    """Files inside a workspace folder: vault (immutable originals), versions, manifests, staging."""

    def stage_upload(self, workspace_id: str, chunks: Iterable[bytes], max_bytes: int) -> StoredUpload:
        """Stream an upload to ``staging/`` (FileTooLargeError above ``max_bytes``)."""
        ...

    def vault_upload(self, workspace_id: str, staged: StoredUpload, ext: str) -> StoredUpload:
        """Move an accepted staged upload into the read-only vault; returns the vault relpath."""
        ...

    def discard_upload(self, workspace_id: str, staged: StoredUpload) -> None: ...

    def path(self, workspace_id: str, relpath: str) -> Path: ...

    def copy_to_version(self, workspace_id: str, source_relpath: str, target_relpath: str) -> StoredUpload:
        """Byte copy (fsync + hash check) of a vault file into ``versions/`` — v0001."""
        ...

    def staging_relpath(self, save_id: str, ext: str) -> str: ...

    def promote(self, workspace_id: str, staged_relpath: str, target_relpath: str) -> None: ...

    def write_manifest(
        self, workspace_id: str, version_id: str, manifest: dict[str, Any]
    ) -> tuple[str, str]: ...

    def read_manifest(self, workspace_id: str, relpath: str) -> dict[str, Any]: ...

    def delete_derived(self, workspace_id: str, relpath: str) -> None:
        """Delete a staging/version/manifest file. Refuses vault paths."""
        ...

    def sha256(self, workspace_id: str, relpath: str) -> str: ...


@dataclass(frozen=True, slots=True)
class NewSourceFile:
    display_name: str
    original_filename: str
    format: FileFormat
    sha256: str
    size_bytes: int
    vault_relpath: str


@dataclass(frozen=True, slots=True)
class ColumnStats:
    col_index: int
    header: str | None
    inferred_type: str
    non_empty: int
    hidden: bool


@dataclass(frozen=True, slots=True)
class NewRecord:
    row: int
    values: Sequence[dict[str, Any] | None]  # CellValue dicts (cell_to_dict), None = empty
    row_hash: str
    search_text: str


@dataclass(frozen=True, slots=True)
class ImportCompletion:
    inspection: InspectionResult
    version_relpath: str
    version_sha256: str
    version_size: int
    version_id: str
    manifest_relpath: str
    manifest_sha256: str


@dataclass(frozen=True, slots=True)
class SaveContext:
    file: SourceFile
    base_version_id: str
    base_version_no: int
    base_relpath: str
    summary: dict[str, Any]  # manifest summary of the base version
    csv_dialect: dict[str, Any] | None
    vault_relpath: str = ""  # the untouched original (restore-original copies it)


@dataclass(frozen=True, slots=True)
class SaveCommit:
    save_id: str
    file_id: str
    new_version_id: str
    new_version_no: int
    relpath: str
    sha256: str
    size: int
    verification: dict[str, Any]
    manifest_relpath: str
    manifest_sha256: str
    inspection: InspectionResult
    item_ids: tuple[str, ...]
    operation_ids: tuple[str, ...]


class FileRepository(Protocol):
    # ---- files
    def add_file(self, workspace_id: str, new: NewSourceFile) -> tuple[SourceFile, bool]:
        """(file, duplicate). A duplicate (same sha256 among active files) returns the existing file."""
        ...

    def get_file(self, workspace_id: str, file_id: str) -> SourceFile: ...

    def list_files(
        self, workspace_id: str, status: FileStatus | None, page: PageRequest
    ) -> Page[SourceFile]: ...

    def remove_file(self, workspace_id: str, file_id: str, expected_revision: int) -> SourceFile: ...

    def history(self, workspace_id: str, file_id: str) -> list[dict[str, Any]]: ...

    def file_options(self, workspace_id: str, file_id: str) -> dict[str, Any]: ...

    def risk_details(self, workspace_id: str, file_id: str) -> list[dict[str, Any]]:
        """Risk flags of the current version as stored at analysis time (code, level, reasonKey, …)."""
        ...

    def locate(self, kind: str, entity_id: str) -> str:
        """Workspace id owning a ``file`` / ``worksheet`` / ``save`` / ``operation`` id among the opened
        workspaces. Raises NotFoundError."""
        ...

    def set_header_override(
        self,
        workspace_id: str,
        file_id: str,
        sheet_index: int,
        header_row: int | None,
        expected_revision: int,
    ) -> None: ...

    # ---- import pipeline
    def begin_analysis(self, workspace_id: str, file_id: str) -> None: ...

    def add_worksheet(self, workspace_id: str, file_id: str, sheet: SheetInfo) -> str: ...

    def add_records(self, workspace_id: str, worksheet_id: str, records: Sequence[NewRecord]) -> None: ...

    def finish_worksheet(
        self,
        workspace_id: str,
        worksheet_id: str,
        sheet: SheetInfo,
        header_row: int | None,
        data_first_row: int | None,
        data_last_row: int | None,
        columns: Sequence[ColumnStats],
    ) -> None: ...

    def complete_import(self, workspace_id: str, file_id: str, done: ImportCompletion) -> SourceFile: ...

    def fail_import(self, workspace_id: str, file_id: str, error: dict[str, Any]) -> None: ...

    # ---- reads
    def worksheets(self, workspace_id: str, file_id: str) -> list[Worksheet]: ...

    def worksheet(self, workspace_id: str, worksheet_id: str) -> Worksheet: ...

    def columns(self, workspace_id: str, worksheet_id: str) -> list[WorksheetColumn]: ...

    def rows(self, workspace_id: str, worksheet_id: str, start_row: int, limit: int) -> list[RecordView]: ...

    def records(self, workspace_id: str, uids: Sequence[str]) -> list[RecordView]: ...

    def manifest_info(self, workspace_id: str, file_id: str) -> tuple[VersionInfo, str, dict[str, Any]]:
        """(current version, manifest relpath, manifest summary)."""
        ...

    # ---- operations
    def record_operation(self, workspace_id: str, op: NewOperation, expected_revision: int) -> Operation: ...

    def get_operation(self, workspace_id: str, operation_id: str) -> Operation: ...

    def preview_operation(
        self, workspace_id: str, op: NewOperation, token_hash: str, expected_revision: int
    ) -> Operation: ...

    def approve_operation(self, workspace_id: str, operation_id: str, token_hash: str) -> Operation: ...

    def reject_operation(self, workspace_id: str, operation_id: str, reason: str | None) -> Operation: ...

    def operation_preview_items(self, workspace_id: str, operation_id: str) -> list[NewOperationItem]: ...

    def list_operations(
        self, workspace_id: str, flt: OperationFilter, page: PageRequest
    ) -> Page[Operation]: ...

    def pending_items(self, workspace_id: str, file_id: str) -> list[PendingItem]: ...

    # ---- save (ADR-037)
    def save_context(self, workspace_id: str, file_id: str) -> SaveContext: ...

    def get_save(self, workspace_id: str, save_id: str) -> dict[str, Any]:
        """Journal row as API data: id, fileId, state, baseVersionId, newVersionId, error, verification."""
        ...

    def begin_save(
        self, workspace_id: str, file_id: str, save_id: str, base_version_id: str, staged: str
    ) -> None: ...

    def mark_save_verified(self, workspace_id: str, save_id: str, target: str, sha256: str) -> None: ...

    def commit_save(self, workspace_id: str, commit: SaveCommit) -> VersionInfo: ...

    def abort_save(self, workspace_id: str, save_id: str, error: dict[str, Any]) -> None: ...

    def record_rejection(self, workspace_id: str, filename: str, error: dict[str, Any]) -> None:
        """Audit an upload refused by the content checks (nothing else is stored)."""
        ...

    def purge_version(self, workspace_id: str, version_id: str) -> str | None:
        """Mark a superseded version purged; returns its relpath (file to delete) or None."""
        ...
