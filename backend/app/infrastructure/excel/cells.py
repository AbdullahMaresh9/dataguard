"""XML-level cell → typed ``CellValue`` (API_CONTRACTS.md §3, EXCEL_PRESERVATION.md §8)."""

from __future__ import annotations

from dataclasses import dataclass, field

from openpyxl.formula.translate import Translator, TranslatorError

from app.domain.rules.excel_dates import serial_to_iso
from app.domain.value_objects.cell import CellValue
from app.infrastructure.excel.ooxml import SharedStrings, StylesInfo
from app.infrastructure.excel.sheet_reader import RawCell


@dataclass(slots=True)
class CellDecoder:
    sst: SharedStrings
    styles: StylesInfo
    date1904: bool
    _shared: dict[str, tuple[str, str]] = field(default_factory=dict)  # si → (master ref, formula)

    def reset_sheet(self) -> None:
        self._shared.clear()

    def decode(self, c: RawCell) -> CellValue | None:
        """None for a cell with neither value nor style (equivalent to an absent cell)."""
        cached = self._plain(c)
        if c.f_attrs is not None:
            kind = c.f_attrs.get("t", "normal")
            formula = c.f_text or ""
            if kind == "shared":
                si = c.f_attrs.get("si", "")
                if formula:
                    self._shared[si] = (c.ref, formula)
                elif si in self._shared:
                    origin, master = self._shared[si]
                    try:
                        formula = Translator("=" + master, origin=origin).translate_formula(c.ref)[1:]
                    except TranslatorError:
                        formula = ""
            fk = kind if kind in ("normal", "shared", "array") else "normal"
            return CellValue(
                "f",
                formula=formula,
                cached=None if cached.t == "z" else cached,
                kind=fk,  # type: ignore[arg-type]
                style=c.s,
            )
        if cached.t == "z" and c.s is None:
            return None
        return cached

    def _plain(self, c: RawCell) -> CellValue:
        t, v, style = c.t, c.v, c.s
        if t == "inlineStr":
            text, rich = c.inline or ("", False)
            return CellValue("s", text, rich=rich, style=style)
        if v is None:
            return CellValue("z", style=style)
        if t == "s":
            try:
                text, rich = self.sst.get(int(v))
            except (ValueError, IndexError):
                return CellValue("e", "#REF!", style=style)
            return CellValue("s", text, rich=rich, style=style)
        if t == "str":
            return CellValue("s", v, style=style)
        if t == "b":
            return CellValue("b", "1" if v.strip() in ("1", "true") else "0", style=style)
        if t == "e":
            return CellValue("e", v, style=style)
        if t == "d":
            return CellValue("d", v, style=style)
        if self.styles.is_date(style):
            iso = serial_to_iso(v, self.date1904)
            if iso is not None:
                return CellValue("d", iso, serial=v, style=style)
        return CellValue("n", v, style=style)
