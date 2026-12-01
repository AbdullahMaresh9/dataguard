"""Legacy XLS — read-only through python-calamine (EXCEL_PRESERVATION.md §7.4).

Values only: styles, formulas and XLS-specific features are not available. Saving is refused
(``FILE_NOT_EDITABLE``); the export path (XLS → XLSX conversion, Q-01) is a later phase.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from python_calamine import CalamineWorkbook

from app.domain.errors import CorruptFileError
from app.domain.value_objects.cell import CellValue


def to_cell(value: Any) -> CellValue | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return CellValue("b", "1" if value else "0")
    if isinstance(value, int):
        return CellValue("n", str(value))
    if isinstance(value, float):
        return CellValue("n", str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value))
    if isinstance(value, dt.datetime):
        return CellValue(
            "d",
            value.isoformat(timespec="seconds") if value.time() != dt.time() else value.date().isoformat(),
        )
    if isinstance(value, dt.date):
        return CellValue("d", value.isoformat())
    if isinstance(value, dt.time):
        return CellValue("d", value.isoformat(timespec="seconds"))
    if isinstance(value, dt.timedelta):
        return CellValue("n", repr(value.total_seconds() / 86400))
    return CellValue("s", str(value))


def read_xls(path: Path) -> Iterator[tuple[str, Iterator[tuple[int, tuple[CellValue | None, ...]]]]]:
    try:
        wb = CalamineWorkbook.from_path(str(path))
    except Exception as exc:
        raise CorruptFileError("legacy workbook cannot be read", {"reason": "xls_read"}) from exc
    for name in wb.sheet_names:
        try:
            data = wb.get_sheet_by_name(name).to_python(skip_empty_area=False)
        except Exception as exc:
            raise CorruptFileError("legacy worksheet cannot be read", {"reason": "xls_sheet"}) from exc

        def rows(data: list[list[Any]] = data) -> Iterator[tuple[int, tuple[CellValue | None, ...]]]:
            for i, values in enumerate(data, start=1):
                cells = [to_cell(v) for v in values]
                while cells and cells[-1] is None:
                    cells.pop()
                yield i, tuple(cells)

        yield name, rows()
