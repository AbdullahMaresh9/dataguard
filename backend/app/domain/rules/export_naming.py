"""Output file names for exports (FR-12.03). Pure: no filesystem access.

A name is a single path component: separators, Windows-forbidden characters and control characters
are replaced, reserved device names are prefixed, trailing dots/spaces are trimmed and the length is
capped. The extension is always the export format (an ``.xlsm`` never leaves as ``.xlsx``).
"""

from __future__ import annotations

import re
import unicodedata

MAX_STEM = 120
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_KNOWN_EXT = (".xlsx", ".xlsm", ".xls", ".csv")


def _stem(name: str) -> str:
    lower = name.lower()
    for ext in _KNOWN_EXT:
        if lower.endswith(ext):
            return name[: -len(ext)]
    return name


def safe_stem(raw: str) -> str:
    text = unicodedata.normalize("NFC", raw)
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("Cf", "Cc") or ch == " ")
    text = _FORBIDDEN.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip().rstrip(". ")
    text = text.lstrip(".")  # no hidden/dot files
    if len(text) > MAX_STEM:
        text = text[:MAX_STEM].rstrip(". ")
    if not text:
        text = "export"
    if text.split(".")[0].upper() in _RESERVED:
        text = "_" + text
    return text


def export_file_name(requested: str | None, display_name: str, version_no: int, fmt: str) -> str:
    """The requested name (sanitised) or ``<original stem>-corrected-v<N>``, with the format's extension."""
    if requested is not None and requested.strip():
        stem = safe_stem(_stem(requested.strip()))
    else:
        stem = safe_stem(f"{_stem(display_name)}-corrected-v{version_no}")
    return f"{stem}.{fmt}"
