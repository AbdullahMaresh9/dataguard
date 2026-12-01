"""Search text for the records FTS index (Phase 4 adds Arabic normalisation, ADR-019)."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable

from app.domain.value_objects.cell import CellValue


def search_text(cells: Iterable[CellValue | None]) -> str:
    parts: list[str] = []
    for c in cells:
        if c is None or c.is_empty:
            continue
        base = c.cached if c.t == "f" and c.cached is not None else c
        if base.raw:
            parts.append(base.raw)
    text = unicodedata.normalize("NFKC", " ".join(parts)).casefold()
    return " ".join(text.split())
