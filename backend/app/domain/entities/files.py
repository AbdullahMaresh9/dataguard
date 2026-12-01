"""Source files, worksheets and versions (DATABASE.md §4.1-4.2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.domain.value_objects.cell import CellValue


class FileFormat(StrEnum):
    XLSX = "xlsx"
    XLSM = "xlsm"
    CSV = "csv"
    XLS = "xls"


class FileStatus(StrEnum):
    NEW = "new"
    ANALYZING = "analyzing"
    ANALYZED = "analyzed"
    HAS_ISSUES = "has_issues"
    PROCESSED = "processed"
    FAILED = "failed"
    REMOVED = "removed"


class Compatibility(StrEnum):
    FULL = "full"
    LIMITED = "limited"
    READ_ONLY = "read_only"
    BLOCKED = "blocked"


class RiskLevel(StrEnum):
    INFO = "info"
    WARN = "warn"
    BLOCK = "block"


@dataclass(frozen=True, slots=True)
class RiskFlag:
    """One finding of the risk assessment. ``reason_key`` is an i18n key (no translated text)."""

    code: str
    level: RiskLevel
    reason_key: str
    sheet: str | None = None
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class VersionInfo:
    id: str
    version_no: int
    sha256: str
    kind: str


@dataclass(frozen=True, slots=True)
class SourceFile:
    id: str
    display_name: str
    original_filename: str
    format: FileFormat
    sha256: str
    size_bytes: int
    status: FileStatus
    compatibility: Compatibility | None
    sheet_count: int | None
    record_count: int | None
    current_version: VersionInfo | None
    error: dict[str, Any] | None
    created_at: str
    replaced_by_id: str | None = None
    pending_changes: int = 0
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WorksheetColumn:
    col_index: int
    letter: str
    header: str | None
    inferred_type: str | None
    is_hidden: bool
    non_empty: int


@dataclass(frozen=True, slots=True)
class Worksheet:
    id: str
    file_id: str
    index: int
    name: str
    state: str
    dimension: str | None
    max_row: int
    max_col: int
    header_row: int | None
    data_first_row: int | None
    data_last_row: int | None
    is_rtl: bool
    is_protected: bool
    editable: bool
    features: dict[str, Any]
    record_count: int


@dataclass(frozen=True, slots=True)
class CellEdit:
    """A new value for one existing cell position (no structural change, ADR-036)."""

    worksheet_id: str
    row: int
    col: int
    value: CellValue


@dataclass(frozen=True, slots=True)
class SaveResult:
    save_id: str
    version: VersionInfo
    cells_written: int
