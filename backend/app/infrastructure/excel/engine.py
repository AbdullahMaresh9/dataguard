"""``WorkbookEngine`` adapter: format dispatch for probe / inspect / write+verify."""

from __future__ import annotations

import base64
import hashlib
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.domain.entities.files import Compatibility, FileFormat, RiskFlag, RiskLevel
from app.domain.entities.inspection import (
    FileProbe,
    InspectionResult,
    RowSink,
    SaveArtifact,
    SavePlan,
    SheetInfo,
    SheetRow,
)
from app.domain.entities.structure import StructureReport, StructureSpec
from app.domain.errors import CorruptFileError, FileNotEditableError, PreservationRiskBlockedError
from app.domain.value_objects.cell import CellValue
from app.infrastructure.excel import csv_io
from app.infrastructure.excel.container import SafetyLimits, probe
from app.infrastructure.excel.inspector import GENERATOR, MANIFEST_VERSION, inspect_ooxml
from app.infrastructure.excel.patch_writer import CellPatch, SheetPatchSpec, WorkbookContext, write_patched
from app.infrastructure.excel.structure_writer import plan_structure, write_structure
from app.infrastructure.excel.verifier import ExpectedCell, verify_ooxml
from app.infrastructure.excel.xls_reader import read_xls
from app.infrastructure.filesystem.atomic import sha256_of


class ExcelEngine:
    def __init__(self, limits: SafetyLimits | None = None) -> None:
        self._limits = limits or SafetyLimits()

    # ------------------------------------------------------------------ probe
    def probe(self, path: Path, declared_ext: str) -> FileProbe:
        result = probe(path, declared_ext, self._limits)
        return FileProbe(format=result.format, warnings=result.warnings, main_part=result.main_part)

    # ------------------------------------------------------------------ inspect
    def inspect(self, path: Path, probe: FileProbe, sink: RowSink, *, sheet_name: str) -> InspectionResult:
        if probe.format in (FileFormat.XLSX, FileFormat.XLSM):
            assert probe.main_part is not None
            return inspect_ooxml(path, probe.format, probe.main_part, sink, probe.warnings)
        if probe.format is FileFormat.CSV:
            return self._inspect_csv(path, sink, sheet_name, probe.warnings)
        return self._inspect_xls(path, sink, probe.warnings)

    @staticmethod
    def _file_block(path: Path, fmt: FileFormat) -> dict[str, object]:
        return {"sha256": sha256_of(path), "format": fmt.value, "sizeBytes": path.stat().st_size}

    def _inspect_csv(
        self, path: Path, sink: RowSink, sheet_name: str, warnings: tuple[str, ...]
    ) -> InspectionResult:
        text, dialect = csv_io.sniff(path.read_bytes())
        info = SheetInfo(
            index=0,
            name=sheet_name or "CSV",
            kind="csv",
            editable=dialect.roundtrip,
            not_editable_reason=None if dialect.roundtrip else "csv_encoding_roundtrip",
        )
        sink.begin_sheet(info)
        fps = bytearray()
        count = max_col = 0
        for rec, fp in csv_io.record_rows(text, dialect):
            cells = tuple(CellValue("s", f) if f else None for f in rec.fields)
            while cells and cells[-1] is None:
                cells = cells[:-1]
            count += 1
            max_col = max(max_col, len(cells))
            fps += struct.pack(">I", rec.index) + bytes.fromhex(fp)[:16]
            sink.row(SheetRow(row=rec.index, cells=cells, fingerprint=fp))
        info = SheetInfo(
            index=0,
            name=info.name,
            kind="csv",
            editable=info.editable,
            not_editable_reason=info.not_editable_reason,
            max_row=count,
            max_col=max_col,
            row_count=count,
        )
        sink.end_sheet(info)
        flags: list[RiskFlag] = []
        if not dialect.roundtrip:
            flags.append(RiskFlag("CSV_ENCODING_ROUNDTRIP", RiskLevel.WARN, "risk.csv.encodingRoundtrip"))
        if warnings:
            flags.append(RiskFlag("EXTENSION_MISMATCH", RiskLevel.WARN, "risk.workbook.extensionMismatch"))
        manifest = {
            "manifestVersion": MANIFEST_VERSION,
            "generator": GENERATOR,
            "file": self._file_block(path, FileFormat.CSV),
            "csv": {**dialect.to_json(), "records": count, "maxCol": max_col},
            "sheets": [
                {
                    "index": 0,
                    "kind": "csv",
                    "cells": {"rowFingerprints": base64.b64encode(bytes(fps)).decode()},
                }
            ],
        }
        summary = {
            "sheetCount": 1,
            "formulaCount": 0,
            "features": {},
            "flags": [f.code for f in flags],
            "dateStyles": [],
            "date1904": False,
            "warnings": list(warnings),
        }
        return InspectionResult(
            format=FileFormat.CSV,
            sheets=(info,),
            manifest=manifest,
            summary=summary,
            flags=tuple(flags),
            compatibility=Compatibility.FULL if dialect.roundtrip else Compatibility.READ_ONLY,
            csv_dialect=dialect.to_json(),
        )

    def _inspect_xls(self, path: Path, sink: RowSink, warnings: tuple[str, ...]) -> InspectionResult:
        sheets: list[SheetInfo] = []
        for index, (name, rows) in enumerate(read_xls(path)):
            info = SheetInfo(
                index=index, name=name, kind="xls", editable=False, not_editable_reason="xls_read_only"
            )
            sink.begin_sheet(info)
            count = max_row = max_col = 0
            for r, cells in rows:
                if not cells:
                    continue
                count += 1
                max_row, max_col = r, max(max_col, len(cells))
                fp = hashlib.sha256(repr(cells).encode()).hexdigest()
                sink.row(SheetRow(row=r, cells=cells, fingerprint=fp))
            info = SheetInfo(
                index=index,
                name=name,
                kind="xls",
                editable=False,
                not_editable_reason="xls_read_only",
                max_row=max_row,
                max_col=max_col,
                row_count=count,
            )
            sink.end_sheet(info)
            sheets.append(info)
        if not sheets:  # every real workbook has at least one sheet: the BIFF stream is damaged
            raise CorruptFileError("legacy workbook has no sheets", {"reason": "xls_no_sheets"})
        flags = (RiskFlag("READ_ONLY_FORMAT", RiskLevel.BLOCK, "risk.workbook.xlsReadOnly"),)
        manifest = {
            "manifestVersion": MANIFEST_VERSION,
            "generator": GENERATOR,
            "file": self._file_block(path, FileFormat.XLS),
            "sheets": [
                {"index": s.index, "kind": "xls", "name": s.name, "rows": s.row_count} for s in sheets
            ],
        }
        summary = {
            "sheetCount": len(sheets),
            "formulaCount": 0,
            "features": {},
            "flags": ["READ_ONLY_FORMAT"],
            "dateStyles": [],
            "date1904": False,
            "warnings": list(warnings),
        }
        return InspectionResult(
            format=FileFormat.XLS,
            sheets=tuple(sheets),
            manifest=manifest,
            summary=summary,
            flags=flags,
            compatibility=Compatibility.READ_ONLY,
        )

    # ------------------------------------------------------------------ write + verify
    def write_verified(
        self, base: Path, staged: Path, plan: SavePlan, on_written: Callable[[], None] | None = None
    ) -> SaveArtifact:
        if plan.format is FileFormat.XLS:
            raise FileNotEditableError("XLS files are read-only", {"format": "xls"})
        if plan.format is FileFormat.CSV:
            if plan.csv_dialect is None:
                raise FileNotEditableError("CSV dialect unknown", {"format": "csv"})
            dialect = csv_io.CsvDialect.from_json(plan.csv_dialect)
            if not dialect.roundtrip:
                raise FileNotEditableError("CSV encoding is not round-trippable", {"format": "csv"})
            edits: dict[int, dict[int, str]] = {}
            for sheet in plan.sheets:
                for row, col, value in sheet.cells:
                    if value.t not in ("s", "z"):
                        raise PreservationRiskBlockedError("CSV holds text only", {"reason": "csv_text_only"})
                    edits.setdefault(row, {})[col] = value.raw if value.t == "s" else ""
            sha = csv_io.write_patched_csv(base, staged, dialect, edits)
            if on_written is not None:
                on_written()
            report = csv_io.verify_csv(base, staged, dialect, edits)
            return SaveArtifact(sha256=sha, size=staged.stat().st_size, verification=report)
        assert plan.main_part is not None
        specs = [
            SheetPatchSpec(
                part=s.part or "",
                cells=[CellPatch(r, c, v) for r, c, v in s.cells],
                col_styles=s.col_styles,
            )
            for s in plan.sheets
            if s.cells
        ]
        if any(not s.part for s in specs):
            raise PreservationRiskBlockedError(
                "sheet has no worksheet part", {"reason": "sheet_not_editable"}
            )
        ctx = WorkbookContext(plan.main_part, plan.date1904, plan.has_formulas, plan.calc_chain_part)
        write = write_patched(base, staged, ctx, specs)
        if on_written is not None:
            on_written()
        expected = [ExpectedCell(s.part, c.row, c.col, c.value) for s in specs for c in s.cells]
        report = verify_ooxml(
            base, staged, plan.main_part, expected, write, {s.part: s.col_styles for s in specs}
        )
        return SaveArtifact(sha256=sha256_of(staged), size=staged.stat().st_size, verification=report)


class NullSink:
    """Used when only the manifest of a file is needed (new version after a save)."""

    wants_rows = False

    def begin_sheet(self, sheet: SheetInfo) -> None:
        return None

    def row(self, row: SheetRow) -> None:
        return None

    def end_sheet(self, sheet: SheetInfo) -> None:
        return None


class ExcelStructureWriter:
    """Whole-row/column deletion (``structure_writer``) behind the ``StructureWriter`` port."""

    def plan(self, path: Path, fmt: str, spec: StructureSpec) -> StructureReport:
        return plan_structure(path, fmt, spec)

    def write(
        self, base: Path, staged: Path, fmt: str, spec: StructureSpec
    ) -> tuple[StructureReport, dict[str, Any], str, int]:
        report, verification = write_structure(base, staged, fmt, spec)
        return report, verification, sha256_of(staged), staged.stat().st_size
