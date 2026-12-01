"""Immutable vault of imported originals (ADR-004).

Bytes are streamed to ``staging/`` while hashing, fsynced, re-hashed from disk, then moved to
``vault/originals/<sha256>.<ext>`` and marked read-only. Nothing in the application opens a vault
file for writing again; the user's own file is never touched (uploads are copies).
"""

from __future__ import annotations

import contextlib
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from app.domain.errors import FileTooLargeError, IntegrityViolationError, ValidationFailedError
from app.infrastructure.filesystem.atomic import fsync_directory, sha256_of, temp_path_for, write_stream_to

ALLOWED_EXTENSIONS = frozenset({"xlsx", "xlsm", "csv", "xls"})


@dataclass(frozen=True, slots=True)
class StoredOriginal:
    sha256: str
    size: int
    relpath: str  # relative to the workspace root, POSIX separators
    already_present: bool


@dataclass(frozen=True, slots=True)
class StagedUpload:
    path: Path
    sha256: str
    size: int


class FileVault:
    def __init__(self, workspace_root: Path) -> None:
        self._root = workspace_root
        self._originals = workspace_root / "vault" / "originals"
        self._staging = workspace_root / "staging"

    def stage(self, chunks: Iterable[bytes], *, max_bytes: int) -> StagedUpload:
        """Stream an upload into ``staging/`` (hashing on the way). Content checks happen next;
        only accepted files reach the vault (``commit``)."""
        self._staging.mkdir(parents=True, exist_ok=True)
        tmp = temp_path_for(self._staging / "upload.bin")
        try:
            written = write_stream_to(tmp, chunks, max_bytes=max_bytes)
        except OverflowError as exc:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()
            raise FileTooLargeError("file exceeds the configured limit", {"maxBytes": max_bytes}) from exc
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()
            raise
        return StagedUpload(path=tmp, sha256=written.sha256, size=written.size)

    def commit(self, staged: StagedUpload, extension: str) -> StoredOriginal:
        """Move a staged upload to ``vault/originals/<sha256>.<ext>`` (read-only). Consumes ``staged``."""
        ext = extension.lower().lstrip(".")
        try:
            if ext not in ALLOWED_EXTENSIONS:
                raise ValidationFailedError("unsupported extension", {"extension": ext})
            self._originals.mkdir(parents=True, exist_ok=True)
            # Re-hash what actually landed on disk before trusting it.
            if sha256_of(staged.path) != staged.sha256:
                raise IntegrityViolationError("staged copy does not match streamed bytes")
            target = self._originals / f"{staged.sha256}.{ext}"
            if target.exists():
                if sha256_of(target) != staged.sha256:
                    raise IntegrityViolationError(
                        "existing vault file is corrupted", {"sha256": staged.sha256}
                    )
                present = True
            else:
                staged.path.replace(target)
                fsync_directory(self._originals)
                present = False
            _make_read_only(target)
            return StoredOriginal(
                sha256=staged.sha256,
                size=staged.size,
                relpath=target.relative_to(self._root).as_posix(),
                already_present=present,
            )
        finally:
            self.discard(staged)

    @staticmethod
    def discard(staged: StagedUpload) -> None:
        with contextlib.suppress(FileNotFoundError):
            staged.path.unlink()

    def store_original(self, chunks: Iterable[bytes], extension: str, *, max_bytes: int) -> StoredOriginal:
        ext = extension.lower().lstrip(".")
        if ext not in ALLOWED_EXTENSIONS:
            raise ValidationFailedError("unsupported extension", {"extension": ext})
        return self.commit(self.stage(chunks, max_bytes=max_bytes), ext)

    def path_of(self, relpath: str) -> Path:
        path = (self._root / relpath).resolve()
        if not path.is_relative_to(self._originals.resolve()):
            raise ValidationFailedError("not a vault path")
        return path

    def verify(self, relpath: str, expected_sha256: str) -> bool:
        return sha256_of(self.path_of(relpath)) == expected_sha256


def _make_read_only(path: Path) -> None:
    mode = path.stat().st_mode
    path.chmod(mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
