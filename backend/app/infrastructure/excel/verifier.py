"""Post-write verification (EXCEL_PRESERVATION.md §6) — independent of the writer.

The staged file is compared with the base version it was derived from:
* package: same part list and order (minus an allowed calcChain removal); every part outside the
  allowed set is byte-identical; ``workbook.xml`` may differ only in ``calcPr``;
* every patched worksheet: identical non-data elements and dimension; identical rows except the
  target rows; inside target rows only target cells differ, keep their style ``s`` and hold the
  requested value; formula count changes exactly as the edit implies;
* the file opens with an independent reader (openpyxl, read-only).
Any failure raises ``VerificationFailedError``; the caller deletes the staged file.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl

from app.domain.errors import VerificationFailedError
from app.domain.rules.excel_dates import iso_to_serial
from app.domain.value_objects.cell import CellValue, cell_ref
from app.infrastructure.excel.cells import CellDecoder
from app.infrastructure.excel.ooxml import read_shared_strings, read_styles, read_workbook
from app.infrastructure.excel.patch_writer import WriteReport
from app.infrastructure.excel.sheet_reader import RawRow, SheetScanner

_CALCPR = re.compile(rb"<(?:[A-Za-z_][\w.\-]*:)?calcPr\b[^>]*>(?:</(?:[A-Za-z_][\w.\-]*:)?calcPr>)?")


@dataclass(frozen=True, slots=True)
class ExpectedCell:
    part: str
    row: int
    col: int
    value: CellValue


def _fail(check: str, **params: object) -> VerificationFailedError:
    return VerificationFailedError("post-write verification failed", {"check": check, **params})


def _sha(zf: zipfile.ZipFile, name: str) -> str:
    h = hashlib.sha256()
    with zf.open(name) as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def values_match(expected: CellValue, actual: CellValue | None, date1904: bool) -> bool:
    if expected.t == "z":
        return actual is None or actual.t == "z"
    if actual is None:
        return False
    if expected.t == "f":
        return actual.t == "f" and (actual.formula or "") == (expected.formula or "").removeprefix("=")
    if expected.t == "d":
        serial = expected.serial or iso_to_serial(expected.raw, date1904)
        if actual.t == "d":
            return _num_eq(actual.serial or iso_to_serial(actual.raw, date1904), serial)
        return actual.t == "n" and _num_eq(actual.raw, serial)
    if expected.t == "n":
        if actual.t == "d":  # a number written into a date-styled cell decodes as a date serial
            return actual.serial is not None and _num_eq(actual.serial, expected.raw)
        return actual.t == "n" and _num_eq(actual.raw, expected.raw)
    return actual.t == expected.t and actual.raw == expected.raw


def _num_eq(a: str, b: str) -> bool:
    try:
        return Decimal(a) == Decimal(b)
    except InvalidOperation:
        return False


def _rows(zf: zipfile.ZipFile, part: str, target_rows: set[int]) -> tuple[SheetScanner, Iterator[RawRow]]:
    # Only target rows are decoded cell by cell; every other row is compared by fingerprint.
    scanner = SheetScanner(zf, part, keep_fingerprints=False, decode_rows=target_rows, cell_keys=True)
    return scanner, scanner.rows()


def verify_ooxml(
    base: Path,
    staged: Path,
    main_part: str,
    expected: Sequence[ExpectedCell],
    write: WriteReport,
    col_styles: dict[str, dict[int, int]] | None = None,
) -> dict[str, Any]:
    checks: list[str] = []
    col_styles = col_styles or {}
    targets: dict[str, dict[tuple[int, int], CellValue]] = {}
    for e in expected:
        targets.setdefault(e.part, {})[(e.row, e.col)] = e.value
    allowed = set(targets) | {main_part}
    if write.removed_parts:
        allowed |= {n for n in write.changed_parts if n not in targets and n != main_part}
    try:
        zb = zipfile.ZipFile(base)
        zs = zipfile.ZipFile(staged)
    except zipfile.BadZipFile as exc:
        raise _fail("zip_opens") from exc
    with zb, zs:
        names_b = [i.filename for i in zb.infolist() if i.filename not in write.removed_parts]
        names_s = [i.filename for i in zs.infolist()]
        if names_b != names_s:
            raise _fail("part_list")
        checks.append("part_list")
        for info in zb.infolist():
            if info.filename in write.removed_parts:
                continue
            sb = _sha(zb, info.filename)
            ss = _sha(zs, info.filename)
            if sb != ss and info.filename not in allowed:
                raise _fail("unexpected_part_change", part=info.filename)
            if info.compress_type != zs.getinfo(info.filename).compress_type:
                raise _fail("compression_changed", part=info.filename)
        checks.append("parts_unchanged")
        wb_b, wb_s = zb.read(main_part), zs.read(main_part)
        if wb_b != wb_s and _CALCPR.sub(b"", wb_b) != _CALCPR.sub(b"", wb_s):
            raise _fail("workbook_changed_beyond_calcpr")
        checks.append("workbook_calcpr_only")
        names = set(names_s)
        wb = read_workbook(zs, main_part, names)
        decoder = CellDecoder(
            sst=read_shared_strings(zs, wb.shared_strings_part),
            styles=read_styles(zs, wb.styles_part),
            date1904=wb.date1904,
        )
        cells_verified = 0
        rows_compared = 0
        for part, cells in targets.items():
            n_cells, n_rows = _verify_sheet(
                zb, zs, part, cells, write, decoder, wb.date1904, col_styles.get(part, {})
            )
            cells_verified += n_cells
            rows_compared += n_rows
        checks += ["non_data_elements", "row_fingerprints", "target_cells", "formula_count"]
        sheet_names = [s.name for s in wb.sheets]
    _independent_reopen(staged, sheet_names)
    checks.append("independent_reopen")
    return {
        "passed": True,
        "checks": checks,
        "partsChanged": sorted(set(write.changed_parts)),
        "partsRemoved": list(write.removed_parts),
        "cellsVerified": cells_verified,
        "rowsCompared": rows_compared,
    }


def _verify_sheet(
    zb: zipfile.ZipFile,
    zs: zipfile.ZipFile,
    part: str,
    cells: dict[tuple[int, int], CellValue],
    write: WriteReport,
    decoder: CellDecoder,
    date1904: bool,
    col_styles: dict[int, int],
) -> tuple[int, int]:
    target_rows = {r for r, _c in cells}
    old_styles = {(c.row, c.col): c.old_style for c in write.cells if c.part == part}
    sb, it_b = _rows(zb, part, target_rows)
    ss, it_s = _rows(zs, part, target_rows)
    decoder.reset_sheet()
    rb = next(it_b, None)
    rs = next(it_s, None)
    verified = 0
    compared = 0
    while rb is not None or rs is not None:
        compared += 1
        if rs is None or (rb is not None and rb.r < rs.r):
            raise _fail("row_missing", part=part)
        if rb is None or rs.r < rb.r:
            # A row element created for a target cell in a previously absent row.
            if rs.r not in target_rows:
                raise _fail("unexpected_row", part=part, row=rs.r)
            for c in rs.cells:
                key = (rs.r, c.col)
                if key not in cells or not values_match(cells[key], decoder.decode(c), date1904):
                    raise _fail("target_value", part=part, ref=c.ref)
                verified += 1
            rs = next(it_s, None)
            continue
        if rb.props_key != rs.props_key:
            raise _fail("row_properties", part=part, row=rb.r)
        if rb.r not in target_rows:
            if rb.fingerprint != rs.fingerprint:
                raise _fail("row_fingerprint", part=part, row=rb.r)
        else:
            before = {c.col: c for c in rb.cells}
            after = {c.col: c for c in rs.cells}
            for col in before.keys() | after.keys():
                key = (rb.r, col)
                if key not in cells:
                    if col not in before or col not in after or before[col].key != after[col].key:
                        raise _fail("non_target_cell", part=part, ref=cell_ref(rb.r, col))
                    continue
                new = after.get(col)
                if not values_match(cells[key], decoder.decode(new) if new else None, date1904):
                    raise _fail("target_value", part=part, ref=cell_ref(rb.r, col))
                old_style = before[col].s if col in before else (col_styles.get(col) or None)
                new_style = new.s if new else None
                if key in old_styles and old_styles[key] is not None:
                    old_style = old_styles[key]
                if new is not None and new_style != old_style:
                    raise _fail("target_style", part=part, ref=cell_ref(rb.r, col))
                verified += 1
            missing = [k for k in cells if k[0] == rb.r and k[1] not in after and cells[k].t != "z"]
            if missing:
                raise _fail("target_missing", part=part, row=rb.r)
        rb = next(it_b, None)
        rs = next(it_s, None)
    if sb.summary.non_data_sha256 != ss.summary.non_data_sha256:
        raise _fail("non_data_elements", part=part)
    if sb.summary.dimension != ss.summary.dimension:
        raise _fail("dimension", part=part)
    delta = write.formula_delta.get(part, 0)
    if ss.summary.formula_count != sb.summary.formula_count + delta:
        raise _fail("formula_count", part=part)
    if (
        sb.summary.array_ranges != ss.summary.array_ranges
        or sb.summary.shared_masters != ss.summary.shared_masters
    ):
        raise _fail("formula_ranges", part=part)
    return verified, compared


def _independent_reopen(staged: Path, sheet_names: list[str]) -> None:
    # A file object, not the path: openpyxl rejects names that do not end in .xlsx/.xlsm (*.tmp).
    with staged.open("rb") as fh:
        try:
            wb = openpyxl.load_workbook(fh, read_only=True, data_only=False, keep_links=True)
        except Exception as exc:
            raise _fail("independent_reopen", error=type(exc).__name__) from exc
        try:
            if wb.sheetnames != sheet_names:
                raise _fail("independent_reopen_sheets")
        finally:
            wb.close()
