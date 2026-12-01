"""Search text for the records FTS index, folded with the Arabic matching rules (ADR-019)."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable

from app.domain.rules.text.arabic import SEARCH_DEFAULT, normalize_arabic
from app.domain.value_objects.cell import CellValue


def search_text(cells: Iterable[CellValue | None]) -> str:
    parts: list[str] = []
    for c in cells:
        if c is None or c.is_empty:
            continue
        base = c.cached if c.t == "f" and c.cached is not None else c
        if base.raw:
            parts.append(base.raw)
    return fold(" ".join(parts))


def fold(text: str) -> str:
    """Search folding: Arabic rules (diacritics, alef forms, digits, ...), NFKC, casefold, one space.

    Applied to the indexed text and to every query alike, so ``أحمد`` finds ``احمد`` and ``١٢``
    finds ``12``. Derived text only: cell values are never changed."""
    text = unicodedata.normalize("NFKC", normalize_arabic(text, SEARCH_DEFAULT)).casefold()
    return " ".join(text.split())
