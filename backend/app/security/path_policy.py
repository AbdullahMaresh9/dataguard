"""Path Guard: writes are only allowed inside explicitly authorised roots (ADR-017 §7)."""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path, PurePath

from app.domain.errors import PathNotAllowedError

_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _norm(p: Path) -> str:
    return os.path.normcase(str(p))


class PathGuard:
    def __init__(self, roots: Iterable[Path]) -> None:
        self._roots = tuple(Path(r).resolve() for r in roots)

    @property
    def roots(self) -> tuple[Path, ...]:
        return self._roots

    def check(self, candidate: str | os.PathLike[str]) -> Path:
        """Return the resolved path if it lies inside an allowed root, else raise.

        Rejects relative paths, ``..`` segments, NTFS alternate data streams and reserved
        Windows device names. Symlinks are resolved first, so a link pointing outside every root
        is rejected too.
        """
        raw = PurePath(os.fspath(candidate))
        if not Path(raw).is_absolute():
            raise PathNotAllowedError("path must be absolute")
        parts = raw.parts[1:] if raw.anchor else raw.parts
        for part in parts:
            if part in ("..", "."):
                raise PathNotAllowedError("relative segments are not allowed")
            if ":" in part:
                raise PathNotAllowedError("alternate data streams are not allowed")
            if part.split(".")[0].upper() in _WINDOWS_RESERVED:
                raise PathNotAllowedError("reserved device name")
        resolved = Path(raw).resolve()
        target = _norm(resolved)
        for root in self._roots:
            base = _norm(root)
            if target == base or target.startswith(base.rstrip(os.sep) + os.sep):
                return resolved
        raise PathNotAllowedError("path outside allowed roots")
