"""Typed cell value (API_CONTRACTS.md §3, EXCEL_PRESERVATION.md §8).

``raw`` is always the literal text as stored in the file, so no precision is lost (a 17-digit
number stays exact). Zero and empty are different values. Formulas carry their cached value.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

CellType = Literal["z", "s", "n", "b", "d", "e", "f"]
FormulaKind = Literal["normal", "shared", "array"]


@dataclass(frozen=True, slots=True)
class CellValue:
    t: CellType
    raw: str = ""
    formula: str | None = None  # without the leading "="
    cached: CellValue | None = None  # formulas only
    kind: FormulaKind | None = None  # formulas only
    rich: bool = False  # text with partial (run-level) formatting
    serial: str | None = None  # dates: the stored serial number
    style: int | None = None  # cellXfs index (s attribute)

    @property
    def is_empty(self) -> bool:
        return self.t == "z"

    def same_content(self, other: CellValue) -> bool:
        """Equality of the stored content, ignoring style and presentation hints."""
        return (self.t, self.raw, self.formula) == (other.t, other.raw, other.formula)


EMPTY = CellValue("z")


def text(value: str) -> CellValue:
    return CellValue("s", value)


def number(raw: str) -> CellValue:
    return CellValue("n", raw)


def column_letter(col: int) -> str:
    """1 → A, 27 → AA."""
    if col < 1:
        raise ValueError(col)
    letters = ""
    while col:
        col, rem = divmod(col - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def column_index(letters: str) -> int:
    result = 0
    for ch in letters.upper():
        if not "A" <= ch <= "Z":
            raise ValueError(letters)
        result = result * 26 + (ord(ch) - 64)
    return result


def split_ref(ref: str) -> tuple[int, int]:
    """ "B25" → (25, 2). Absolute markers ($) are accepted."""
    ref = ref.replace("$", "")
    i = 0
    while i < len(ref) and ref[i].isalpha():
        i += 1
    if i == 0 or i == len(ref) or not ref[i:].isdigit():
        raise ValueError(ref)
    return int(ref[i:]), column_index(ref[:i])


def cell_ref(row: int, col: int) -> str:
    return f"{column_letter(col)}{row}"


# ------------------------------------------------------------------ compact JSON form (DATABASE.md §4.2)
def cell_to_dict(value: CellValue) -> dict[str, object]:
    """``{"t":"s","raw":"…","f":"…","k":"shared","c":{…},"s":3,"rich":1,"serial":"…"}`` — keys omitted
    when empty. Empty cells without a style serialise to ``{"t":"z"}``."""
    out: dict[str, object] = {"t": value.t}
    if value.raw:
        out["raw"] = value.raw
    if value.formula is not None:
        out["f"] = value.formula
    if value.kind is not None:
        out["k"] = value.kind
    if value.cached is not None:
        out["c"] = cell_to_dict(value.cached)
    if value.style is not None:
        out["s"] = value.style
    if value.rich:
        out["rich"] = 1
    if value.serial is not None:
        out["serial"] = value.serial
    return out


def cell_from_dict(data: dict[str, object]) -> CellValue:
    t = str(data.get("t", "z"))
    if t not in ("z", "s", "n", "b", "d", "e", "f"):
        raise ValueError(t)
    cached = data.get("c")
    style = data.get("s")
    kind = data.get("k")
    return CellValue(
        t=t,  # type: ignore[arg-type]
        raw=str(data.get("raw", "")),
        formula=str(data["f"]) if data.get("f") is not None else None,
        cached=cell_from_dict(cached) if isinstance(cached, dict) else None,
        kind=kind if kind in ("normal", "shared", "array") else None,
        rich=bool(data.get("rich")),
        serial=str(data["serial"]) if data.get("serial") is not None else None,
        style=style if isinstance(style, int) else None,
    )


# ------------------------------------------------------------------ ranges / sqref
MAX_ROWS = 1_048_576
MAX_COLS = 16_384


def parse_range(text: str) -> tuple[int, int, int, int]:
    """ "A1:B3" → (1, 1, 3, 2); "B2" → (2, 2, 2, 2); "A:C" and "2:5" (whole columns/rows) accepted."""
    text = text.replace("$", "").strip()
    if "!" in text:
        text = text.rsplit("!", 1)[1]
    first, _, last = text.partition(":")
    last = last or first

    def corner(part: str, is_end: bool) -> tuple[int, int]:
        if part.isdigit():
            return int(part), (MAX_COLS if is_end else 1)
        if part.isalpha():
            return (MAX_ROWS if is_end else 1), column_index(part)
        return split_ref(part)

    r1, c1 = corner(first, False)
    r2, c2 = corner(last, True)
    return min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


def in_range(text: str, row: int, col: int) -> bool:
    try:
        r1, c1, r2, c2 = parse_range(text)
    except ValueError:
        return False
    return r1 <= row <= r2 and c1 <= col <= c2


def in_sqref(sqref: str, row: int, col: int) -> bool:
    return any(in_range(part, row, col) for part in sqref.split() if part)
