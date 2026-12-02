"""``ExportWriter`` adapter (FR-12.04, EXCEL_PRESERVATION.md §6/§9, TEST H/I/P).

A corrected-file export is a byte copy of the current saved (already verified) version. The copy is
verified independently of the code that produced it before anything is published:
* sha256 equals the version recorded in the database (catches a damaged or replaced version file);
* OOXML: the container passes the safety probe, a fresh manifest of the copy equals the stored
  manifest of the version (parts, relationships, sheets, names, styles, merges, CF, DV, tables,
  formulas, row fingerprints — TEST H/I), XLSM keeps its VBA parts and macro-enabled content type
  (TEST EV-05 automated side), and the file reopens with an independent reader (openpyxl);
* CSV: the copy decodes with the recorded dialect.
XLS files are converted (values only) and the result is compared cell by cell with the source.
Any failure raises ``ExportVerificationFailedError``; the caller deletes the staged file.
"""

from __future__ import annotations

import datetime as dt
import os
import zipfile
from pathlib import Path
from typing import Any

import openpyxl

from app.domain.entities.export import ExportArtifact
from app.domain.entities.files import FileFormat
from app.domain.errors import DomainError, ExportVerificationFailedError
from app.infrastructure.excel import csv_io
from app.infrastructure.excel.engine import ExcelEngine, NullSink
from app.infrastructure.excel.xls_convert import python_value, write_xlsx_values
from app.infrastructure.excel.xls_reader import read_xls
from app.infrastructure.filesystem.atomic import sha256_of

MACRO_MAIN = b"application/vnd.ms-excel.sheet.macroEnabled.main+xml"
VBA_PARTS = ("xl/vbaProject.bin", "xl/vbaProjectSignature.bin")


def _fail(check: str, **params: object) -> ExportVerificationFailedError:
    return ExportVerificationFailedError("export verification failed", {"check": check, **params})


# Keys added to the inspector after manifests were first stored: a manifest written by an older
# build lacks them, which is not a difference in the file (the stored value is just unknown).
LATER_MANIFEST_KEYS = frozenset({"sharedRanges"})


def manifest_diff(expected: Any, actual: Any, path: str = "") -> list[str]:
    """Paths where two manifests differ (empty = identical)."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        out: list[str] = []
        for key in sorted(expected.keys() | actual.keys()):
            if key not in expected and key in LATER_MANIFEST_KEYS:
                continue
            if key not in expected or key not in actual:
                out.append(f"{path}/{key}")
            else:
                out += manifest_diff(expected[key], actual[key], f"{path}/{key}")
        return out
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}[len]"]
        out = []
        for i, (a, b) in enumerate(zip(expected, actual, strict=True)):
            out += manifest_diff(a, b, f"{path}[{i}]")
        return out
    return [] if expected == actual else [path or "/"]


def copy_file(source: Path, staged: Path) -> None:
    staged.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as fin, staged.open("xb") as fout:
        while chunk := fin.read(1024 * 1024):
            fout.write(chunk)
        fout.flush()
        os.fsync(fout.fileno())


class ExcelExportWriter:
    def __init__(self, engine: ExcelEngine) -> None:
        self._engine = engine

    # ------------------------------------------------------------------ corrected workbook
    def copy_verified(
        self,
        source: Path,
        staged: Path,
        fmt: str,
        expected_sha256: str,
        expected_manifest: dict[str, Any] | None,
    ) -> ExportArtifact:
        copy_file(source, staged)
        checks: list[str] = []
        sha = sha256_of(staged)
        if sha != expected_sha256:
            raise _fail("sha256_matches_version")
        checks.append("sha256_matches_version")
        report: dict[str, Any] = {"passed": True, "sha256": sha, "valuesOnly": False}
        if fmt in (FileFormat.XLSX.value, FileFormat.XLSM.value):
            report |= self._verify_ooxml(staged, fmt, expected_manifest, checks)
        elif fmt == FileFormat.CSV.value:
            try:
                csv_io.sniff(staged.read_bytes())
            except DomainError as exc:
                raise _fail("csv_decodes") from exc
            checks.append("csv_decodes")
        report["checks"] = checks
        return ExportArtifact(sha256=sha, size=staged.stat().st_size, verification=report)

    def _verify_ooxml(
        self, staged: Path, fmt: str, expected: dict[str, Any] | None, checks: list[str]
    ) -> dict[str, Any]:
        try:
            probe = self._engine.probe(staged, fmt)
        except DomainError as exc:
            raise _fail("container_safe", code=exc.code) from exc
        if probe.format.value != fmt:
            raise _fail("format_kept", format=probe.format.value)
        checks.append("container_safe")
        manifest = self._engine.inspect(staged, probe, NullSink(), sheet_name="").manifest
        if expected is not None:
            diff = manifest_diff(expected, manifest)
            if diff:
                raise _fail("manifest_equal", paths=diff[:5])
            checks.append("manifest_equal")
        has_vba = False
        with zipfile.ZipFile(staged) as zf:
            names = set(zf.namelist())
            content_types = zf.read("[Content_Types].xml")
        if fmt == FileFormat.XLSM.value:
            if MACRO_MAIN not in content_types:
                raise _fail("macro_content_type")
            has_vba = VBA_PARTS[0] in names
            if bool(manifest.get("workbook", {}).get("hasVba")) != has_vba:
                raise _fail("vba_parts")
            checks.append("vba_preserved")
        elif MACRO_MAIN in content_types or VBA_PARTS[0] in names:
            raise _fail("no_macros_in_xlsx")
        sheet_names = [s["name"] for s in manifest.get("workbook", {}).get("sheets", [])]
        _independent_reopen(staged, sheet_names)
        checks.append("independent_reopen")
        sheets = manifest.get("sheets", [])
        return {
            "parts": len(manifest.get("package", {}).get("parts", [])),
            "sheets": len(sheet_names),
            "formulaCount": sum(int(s.get("cells", {}).get("formulaCount", 0)) for s in sheets),
            "vbaPreserved": has_vba,
            "calcChain": manifest.get("workbook", {}).get("calcChain"),
        }

    # ------------------------------------------------------------------ XLS → XLSX
    def convert_xls_verified(self, source: Path, staged: Path) -> ExportArtifact:
        staged.parent.mkdir(parents=True, exist_ok=True)
        stats = write_xlsx_values(source, staged)
        checks = ["written"]
        try:
            probe = self._engine.probe(staged, FileFormat.XLSX.value)
        except DomainError as exc:
            raise _fail("container_safe", code=exc.code) from exc
        if probe.format is not FileFormat.XLSX:
            raise _fail("format_kept", format=probe.format.value)
        checks.append("container_safe")
        compared = _compare_values(source, staged)
        checks += ["sheets", "cell_values", "independent_reopen"]
        sha = sha256_of(staged)
        report: dict[str, Any] = {
            "passed": True,
            "sha256": sha,
            "valuesOnly": True,
            "checks": checks,
            "sheets": stats["sheets"],
            "cells": compared,
            "sanitisedCells": stats["sanitised"],
        }
        return ExportArtifact(sha256=sha, size=staged.stat().st_size, verification=report)


def _independent_reopen(staged: Path, sheet_names: list[str]) -> None:
    with staged.open("rb") as fh:
        try:
            wb = openpyxl.load_workbook(fh, read_only=True, data_only=False, keep_links=True)
        except Exception as exc:
            raise _fail("independent_reopen", error=type(exc).__name__) from exc
        try:
            if sheet_names and wb.sheetnames != sheet_names:
                raise _fail("independent_reopen_sheets")
        finally:
            wb.close()


def _same(expected: Any, actual: Any) -> bool:
    if expected is None:
        return actual is None or actual == ""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual or (isinstance(actual, bool) and bool(expected) == actual)
    if isinstance(expected, int | float) and isinstance(actual, int | float):
        return float(expected) == float(actual)
    if isinstance(expected, dt.datetime | dt.date | dt.time):
        if isinstance(expected, dt.date) and not isinstance(expected, dt.datetime):
            return isinstance(actual, dt.datetime) and actual == dt.datetime.combine(expected, dt.time())
        return bool(expected == actual)
    return bool(expected == actual)


def _compare_values(source: Path, staged: Path) -> int:
    """Every source cell equals the converted cell (and nothing extra was written)."""
    compared = 0
    with staged.open("rb") as fh:
        try:
            wb = openpyxl.load_workbook(fh, read_only=True, data_only=False)
        except Exception as exc:
            raise _fail("independent_reopen", error=type(exc).__name__) from exc
        try:
            src_sheets = list(read_xls(source))
            if [n for n, _rows in src_sheets] != wb.sheetnames and src_sheets:
                raise _fail("sheets")
            for name, rows in src_sheets:
                expected: dict[int, tuple[Any, ...]] = {}
                for r, cells in rows:
                    values = tuple(python_value(c)[0] for c in cells)
                    if any(v is not None for v in values):
                        expected[r] = values
                actual: dict[int, tuple[Any, ...]] = {}
                for r, row in enumerate(wb[name].iter_rows(values_only=True), start=1):
                    values = tuple(row)
                    while values and values[-1] is None:
                        values = values[:-1]
                    if values:
                        actual[r] = values
                if expected.keys() != actual.keys():
                    raise _fail("cell_values", sheet=name, reason="rows")
                for r, exp in expected.items():
                    act = actual[r]
                    width = max(len(exp), len(act))
                    exp_p = exp + (None,) * (width - len(exp))
                    act_p = act + (None,) * (width - len(act))
                    for col, (a, b) in enumerate(zip(exp_p, act_p, strict=True), start=1):
                        if not _same(a, b):
                            raise _fail("cell_values", sheet=name, row=r, col=col)
                        compared += a is not None
        finally:
            wb.close()
    return compared
