"""Results of inspecting a workbook (EXCEL_PRESERVATION.md §3-5). Produced by the Excel adapter,
consumed by the import use case. No cell text appears in ``features`` or ``manifest``."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.domain.entities.files import Compatibility, FileFormat, RiskFlag
from app.domain.value_objects.cell import CellValue


@dataclass(frozen=True, slots=True)
class SheetInfo:
    index: int
    name: str
    state: str = "visible"
    kind: str = "worksheet"  # worksheet | chartsheet | dialogsheet | macrosheet | csv | xls
    part: str | None = None
    dimension: str | None = None
    is_rtl: bool = False
    is_protected: bool = False
    editable: bool = True
    not_editable_reason: str | None = None
    features: dict[str, Any] = field(default_factory=dict)
    # Known after the sheet has been scanned:
    max_row: int = 0
    max_col: int = 0
    row_count: int = 0
    formula_count: int = 0


@dataclass(frozen=True, slots=True)
class SheetRow:
    row: int  # 1-based Excel row (CSV: record number)
    cells: tuple[CellValue | None, ...]  # index 0 = column A; trailing empties trimmed
    fingerprint: str


class RowSink(Protocol):
    """Receives the rows of each sheet while the file is streamed once (import pipeline S6-S8)."""

    def begin_sheet(self, sheet: SheetInfo) -> None: ...

    def row(self, row: SheetRow) -> None: ...

    def end_sheet(self, sheet: SheetInfo) -> None: ...


@dataclass(frozen=True, slots=True)
class InspectionResult:
    format: FileFormat
    sheets: tuple[SheetInfo, ...]
    manifest: dict[str, Any]
    summary: dict[str, Any]  # sheet count, detected features, flags (stored in workbook_manifests)
    flags: tuple[RiskFlag, ...]
    compatibility: Compatibility
    date_styles: frozenset[int] = frozenset()
    date1904: bool = False
    csv_dialect: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class FileProbe:
    format: FileFormat
    warnings: tuple[str, ...] = ()
    main_part: str | None = None


@dataclass(frozen=True, slots=True)
class SheetSavePlan:
    sheet_index: int
    part: str | None
    col_styles: dict[int, int]
    cells: tuple[tuple[int, int, CellValue], ...]  # (row, col, new value)


@dataclass(frozen=True, slots=True)
class SavePlan:
    """Everything the writer needs to derive the next version from the base version."""

    format: FileFormat
    main_part: str | None
    date1904: bool
    has_formulas: bool
    calc_chain_part: str | None
    csv_dialect: dict[str, Any] | None
    sheets: tuple[SheetSavePlan, ...]

    @property
    def cell_count(self) -> int:
        return sum(len(s.cells) for s in self.sheets)


@dataclass(frozen=True, slots=True)
class SaveArtifact:
    sha256: str
    size: int
    verification: dict[str, Any]
