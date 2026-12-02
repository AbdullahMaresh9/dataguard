"""Workbook inspection pipeline for XLSX/XLSM (EXCEL_PRESERVATION.md §3 steps S3-S6, §5).

One pass over the package: part inventory (hash of every part), workbook structure, styles,
shared strings, then each worksheet is streamed once — rows go to the caller's ``RowSink`` while
fingerprints and features are collected for the manifest.
"""

from __future__ import annotations

import base64
import hashlib
import struct
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.domain.entities.files import FileFormat
from app.domain.entities.inspection import InspectionResult, RowSink, SheetInfo, SheetRow
from app.domain.errors import CorruptFileError
from app.domain.rules.preservation import assess_workbook
from app.domain.value_objects.cell import CellValue
from app.infrastructure.excel.cells import CellDecoder
from app.infrastructure.excel.container import content_types
from app.infrastructure.excel.ooxml import (
    Relationship,
    read_rels,
    read_shared_strings,
    read_styles,
    read_table,
    read_workbook,
)
from app.infrastructure.excel.sheet_reader import SheetScanner, SheetSummary
from app.infrastructure.filesystem.atomic import sha256_of

GENERATOR = "dataguard-manifest/0.1"
MANIFEST_VERSION = 1


def pack_fingerprints(fps: list[tuple[int, str]]) -> str:
    """Row fingerprints as base64 of (u32 row, first 16 bytes of the SHA-256) records."""
    buf = bytearray()
    for r, hexdigest in fps:
        buf += struct.pack(">I", r) + bytes.fromhex(hexdigest)[:16]
    return base64.b64encode(bytes(buf)).decode()


def unpack_fingerprints(blob: str) -> dict[int, bytes]:
    raw = base64.b64decode(blob)
    return {struct.unpack(">I", raw[i : i + 4])[0]: raw[i + 4 : i + 20] for i in range(0, len(raw), 20)}


def part_inventory(zf: zipfile.ZipFile) -> list[dict[str, Any]]:
    defaults, overrides = content_types(zf.read("[Content_Types].xml"))
    parts = []
    for info in zf.infolist():
        h = hashlib.sha256()
        try:
            with zf.open(info) as fh:
                while chunk := fh.read(1024 * 1024):
                    h.update(chunk)
        except zipfile.BadZipFile as exc:  # CRC mismatch, truncated data
            raise CorruptFileError("damaged zip entry", {"part": info.filename}) from exc
        ext = info.filename.rsplit(".", 1)[-1].lower() if "." in info.filename else ""
        parts.append(
            {
                "name": info.filename,
                "contentType": overrides.get(info.filename.lower(), defaults.get(ext, "")),
                "sha256": h.hexdigest(),
                "size": info.file_size,
                "compressType": info.compress_type,
            }
        )
    return parts


def _rels_json(rels: list[Relationship]) -> list[dict[str, Any]]:
    return [
        {"source": r.source, "id": r.id, "type": r.type, "target": r.target, "external": r.external}
        for r in rels
    ]


def inspect_ooxml(
    path: Path, fmt: FileFormat, main_part: str, sink: RowSink, warnings: tuple[str, ...]
) -> InspectionResult:
    file_sha = sha256_of(path)
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise CorruptFileError("damaged zip container", {"reason": "bad_zip"}) from exc
    with zf:
        names = {i.filename for i in zf.infolist()}
        parts = part_inventory(zf)
        wb = read_workbook(zf, main_part, names)
        styles = read_styles(zf, wb.styles_part)
        sst = read_shared_strings(zf, wb.shared_strings_part)
        decoder = CellDecoder(sst=sst, styles=styles, date1904=wb.date1904)
        # A sink with ``wants_rows = False`` only needs the manifest: cells are not decoded.
        wants_rows = bool(getattr(sink, "wants_rows", True))
        all_rels: list[Relationship] = list(read_rels(zf, "", names)) + wb.rels
        sheets: list[SheetInfo] = []
        sheet_manifests: list[dict[str, Any]] = []
        for ref in wb.sheets:
            info = SheetInfo(index=ref.index, name=ref.name, state=ref.state, kind=ref.kind, part=ref.part)
            if ref.kind != "worksheet" or ref.part is None or ref.part not in names:
                skip_reason = ref.kind if ref.kind != "worksheet" else "missing_part"
                info = replace(info, editable=False, not_editable_reason=skip_reason)
                sink.begin_sheet(info)
                sink.end_sheet(info)
                sheets.append(info)
                sheet_manifests.append({"index": ref.index, "kind": ref.kind, "part": ref.part})
                continue
            sheet_rels = read_rels(zf, ref.part, names)
            all_rels.extend(sheet_rels)
            sink.begin_sheet(info)
            decoder.reset_sheet()
            scanner = SheetScanner(zf, ref.part, decode_rows=None if wants_rows else frozenset())
            for raw_row in scanner.rows():
                if not wants_rows:
                    continue
                cells: list[CellValue | None] = []
                for c in raw_row.cells:
                    while len(cells) < c.col - 1:
                        cells.append(None)
                    cells.append(decoder.decode(c))
                while cells and cells[-1] is None:
                    cells.pop()
                sink.row(SheetRow(row=raw_row.r, cells=tuple(cells), fingerprint=raw_row.fingerprint))
            summ = scanner.summary
            features = _sheet_features(zf, summ, sheet_rels)
            editable = True
            reason = None
            with zf.open(ref.part) as fh:
                head = fh.read(4)
            if head.startswith((b"\xff\xfe", b"\xfe\xff")):
                editable, reason = False, "utf16_part"
            elif summ.implicit_refs:
                editable, reason = False, "implicit_refs"
            info = replace(
                info,
                dimension=summ.dimension,
                is_rtl=bool(summ.features.get("rightToLeft")),
                is_protected=bool(summ.features.get("protected")),
                editable=editable,
                not_editable_reason=reason,
                features=features,
                max_row=summ.max_row,
                max_col=summ.max_col,
                row_count=summ.row_count,
                formula_count=summ.formula_count,
            )
            sink.end_sheet(info)
            sheets.append(info)
            sheet_manifests.append(_sheet_manifest(ref.index, ref.part, summ, features))
        workbook_facts = {
            "vba": wb.vba_part is not None,
            "externalLinks": wb.external_links,
            "pivotCaches": wb.pivot_caches,
            "workbookProtected": wb.protected,
            "date1904": wb.date1904,
            "extensionMismatch": "EXTENSION_MISMATCH" in warnings,
            "calcChain": wb.calc_chain_part is not None,
        }
        flags, compat = assess_workbook(fmt, workbook_facts, sheets)
        manifest: dict[str, Any] = {
            "manifestVersion": MANIFEST_VERSION,
            "generator": GENERATOR,
            "file": {"sha256": file_sha, "format": fmt.value, "sizeBytes": path.stat().st_size},
            "package": {"parts": parts, "relationships": _rels_json(all_rels)},
            "workbook": {
                "part": wb.part,
                "date1904": wb.date1904,
                "calcPr": wb.calc_pr,
                "sheets": [
                    {
                        "index": s.index,
                        "name": s.name,
                        "sheetId": s.sheet_id,
                        "state": s.state,
                        "part": s.part,
                    }
                    for s in wb.sheets
                ],
                "definedNames": wb.defined_names,
                "protection": wb.protected,
                "hasVba": wb.vba_part is not None,
                "externalLinks": wb.external_links,
                "calcChain": wb.calc_chain_part,
                "sharedStrings": wb.shared_strings_part,
            },
            "styles": {
                "sha256": next((p["sha256"] for p in parts if p["name"] == wb.styles_part), None),
                "cellXfsCount": len(styles.xf_num_fmt),
                "numFmts": {str(k): v for k, v in styles.num_fmts.items()},
            },
            "sheets": sheet_manifests,
            "features": _features_summary(sheets, workbook_facts, parts),
        }
        summary = {
            "sheetCount": len(sheets),
            "formulaCount": sum(s.formula_count for s in sheets),
            "features": manifest["features"],
            "flags": [f.code for f in flags],
            "dateStyles": sorted(styles.date_styles),
            "date1904": wb.date1904,
            "warnings": list(warnings),
            "mainPart": wb.part,
            "calcChainPart": wb.calc_chain_part,
        }
        return InspectionResult(
            format=fmt,
            sheets=tuple(sheets),
            manifest=manifest,
            summary=summary,
            flags=flags,
            compatibility=compat,
            date_styles=styles.date_styles,
            date1904=wb.date1904,
        )


def _sheet_features(zf: zipfile.ZipFile, summ: SheetSummary, rels: list[Relationship]) -> dict[str, Any]:
    f = dict(summ.features)
    f["arrayRanges"] = summ.array_ranges
    f["sharedMasters"] = summ.shared_masters
    f["sharedRanges"] = summ.shared_ranges
    f["richTextCells"] = summ.rich_text_cells
    f["longNumbers"] = summ.long_numbers
    f["formulaCount"] = summ.formula_count
    tables = []
    rel_by_id = {r.id: r for r in rels}
    for rid in f.pop("tableRelIds", []):
        rel = rel_by_id.get(rid)
        if rel is not None and not rel.external and rel.target in zf.namelist():
            tables.append(read_table(zf, rel.target))
    f["tables"] = tables
    f["comments"] = any(r.is_type("comments") or r.is_type("threadedComment") for r in rels)
    f["pivotTables"] = sum(1 for r in rels if r.is_type("pivotTable"))
    f["hiddenCols"] = sorted(
        {c for col in f.get("cols", []) if col.get("hidden") for c in range(col["min"], col["max"] + 1)}
    )[:16384]
    return f


def _sheet_manifest(index: int, part: str, summ: SheetSummary, f: dict[str, Any]) -> dict[str, Any]:
    return {
        "index": index,
        "kind": "worksheet",
        "part": part,
        "dimension": summ.dimension,
        "sheetViews": {"rightToLeft": bool(f.get("rightToLeft")), "pane": f.get("pane")},
        "cols": f.get("cols", []),
        "rowProps": {"count": summ.row_count, "sha256": summ.row_props_sha256},
        "mergeCells": f.get("mergeCells", []),
        "conditionalFormatting": f.get("conditionalFormatting", []),
        "dataValidations": f.get("dataValidations", []),
        "autoFilter": f.get("autoFilter"),
        "tableParts": [t["part"] for t in f.get("tables", [])],
        "hyperlinks": f.get("hyperlinks", 0),
        "drawing": bool(f.get("drawing")),
        "legacyDrawing": bool(f.get("legacyDrawing")),
        "extLst": {"present": bool(f.get("extUris")), "uris": f.get("extUris", [])},
        "protection": bool(f.get("protected")),
        "nonDataElementsSha256": summ.non_data_sha256,
        "cells": {
            "rowFingerprints": pack_fingerprints(summ.fingerprints),
            "rowCount": summ.row_count,
            "maxRow": summ.max_row,
            "maxCol": summ.max_col,
            "formulaCount": summ.formula_count,
            "sharedFormulaCount": summ.shared_formula_count,
            "arrayFormulaCount": summ.array_formula_count,
        },
    }


def _features_summary(
    sheets: list[SheetInfo], wb: dict[str, Any], parts: list[dict[str, Any]]
) -> dict[str, Any]:
    def any_sheet(key: str) -> bool:
        return any(bool(s.features.get(key)) for s in sheets)

    names = [p["name"].lower() for p in parts]
    return {
        "x14ConditionalFormatting": any_sheet("x14ConditionalFormatting"),
        "sparklines": any_sheet("sparklines"),
        "comments": any_sheet("comments"),
        "drawings": any_sheet("drawing"),
        "charts": any("/charts/" in n for n in names),
        "pivot": bool(wb.get("pivotCaches")),
        "slicers": any("/slicers/" in n for n in names),
        "vba": bool(wb.get("vba")),
        "tables": any_sheet("tables"),
        "mergedCells": any_sheet("mergeCells"),
        "dataValidation": any_sheet("dataValidations"),
        "conditionalFormatting": any_sheet("conditionalFormatting"),
        "protectedSheets": any_sheet("protected"),
        "externalLinks": int(wb.get("externalLinks") or 0),
    }
