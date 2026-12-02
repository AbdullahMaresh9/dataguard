"""Legacy XLS → XLSX conversion, values only (EXCEL_PRESERVATION.md §7.4, SRS Q-01).

The only module allowed to *create* a workbook with openpyxl (``write_only``): it converts the
user's own read-only XLS file and is not a report (ADR-038). Formats, formulas and XLS-specific
features are not carried over; the UI says so before the export starts. Text is always written as
text (a value starting with ``=`` never becomes a formula). Characters that XLSX cannot store
(control characters) are removed and counted in the verification report.
"""

from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from app.domain.value_objects.cell import CellValue
from app.infrastructure.excel.xls_reader import read_xls

DATE_FORMAT = "yyyy-mm-dd"
DATETIME_FORMAT = "yyyy-mm-dd hh:mm:ss"
TIME_FORMAT = "hh:mm:ss"


def python_value(cell: CellValue | None) -> tuple[Any, str | None, bool]:
    """``(value, number_format, sanitised)`` written for one source cell."""
    if cell is None or cell.t == "z":
        return None, None, False
    if cell.t == "b":
        return cell.raw == "1", None, False
    if cell.t == "n":
        d = Decimal(cell.raw)
        return (
            (int(d) if d == d.to_integral_value() and "e" not in cell.raw.lower() else float(d)),
            None,
            False,
        )
    if cell.t == "d":
        raw = cell.raw
        if "T" in raw:
            return dt.datetime.fromisoformat(raw), DATETIME_FORMAT, False
        if len(raw) == 8 and raw.count(":") == 2:
            return dt.time.fromisoformat(raw), TIME_FORMAT, False
        return dt.date.fromisoformat(raw), DATE_FORMAT, False
    text = ILLEGAL_CHARACTERS_RE.sub("", cell.raw)
    return text, None, text != cell.raw


def write_xlsx_values(source: Path, staged: Path) -> dict[str, int]:
    """Write every sheet of ``source`` into a new XLSX at ``staged`` (must not exist)."""
    wb = Workbook(write_only=True)
    stats = {"sheets": 0, "cells": 0, "sanitised": 0}
    for name, rows in read_xls(source):
        ws = wb.create_sheet(title=name)
        stats["sheets"] += 1
        expected_row = 1
        for r, cells in rows:
            while expected_row < r:  # keep row numbers aligned with the source
                ws.append([])
                expected_row += 1
            out: list[WriteOnlyCell | None] = []
            for cell in cells:
                value, fmt, sanitised = python_value(cell)
                if value is None:
                    out.append(None)
                    continue
                c = WriteOnlyCell(ws, value=value)
                if isinstance(value, str):
                    c.data_type = "s"  # never a formula
                if fmt:
                    c.number_format = fmt
                out.append(c)
                stats["cells"] += 1
                stats["sanitised"] += sanitised
            ws.append(out)
            expected_row = r + 1
    if stats["sheets"] == 0:
        wb.create_sheet(title="Sheet1")
    with staged.open("xb") as fh:
        wb.save(fh)
        fh.flush()
        os.fsync(fh.fileno())
    return stats
