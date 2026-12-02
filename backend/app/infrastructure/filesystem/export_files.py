"""Filesystem side of exports (FR-12.03/.04/.05, ADR-017 §7, TEST P).

Staging lives inside the workspace (``staging/``); a download copy is promoted to ``exports/``.
Publishing to the export folder copies the verified staged file to a temp file *in the target
folder* (same volume ⇒ the final rename is atomic), fsyncs it, re-hashes it, then renames:
* no overwrite: ``os.link`` + unlink on POSIX (fails if the name exists), ``os.rename`` on Windows
  (refuses an existing target) — an existing file is never replaced by accident;
* overwrite (explicitly confirmed): ``os.replace``.
Any failure removes the temp file, so the target folder never holds a partial export.
"""

from __future__ import annotations

import contextlib
import os
import secrets
from pathlib import Path
from typing import BinaryIO

from app.domain.errors import ExportTargetError, ExportVerificationFailedError
from app.infrastructure.filesystem.atomic import fsync_directory, sha256_of
from app.infrastructure.filesystem.workspace_files import LocalWorkspaceFiles


def export_temp_path(target: Path) -> Path:
    return target.parent / f".{target.name}.{secrets.token_hex(6)}.tmp"


class LocalExportFiles:
    def __init__(self, files: LocalWorkspaceFiles) -> None:
        self._files = files

    def staging_path(self, workspace_id: str, export_id: str, ext: str) -> tuple[str, Path]:
        relpath = f"staging/export-{export_id}.{ext}.tmp"
        path = self._files.path(workspace_id, relpath)
        path.parent.mkdir(parents=True, exist_ok=True)
        return relpath, path

    def store_download(self, workspace_id: str, staged_relpath: str, export_id: str, ext: str) -> str:
        target = f"exports/{export_id}.{ext}"
        self._files.promote(workspace_id, staged_relpath, target)
        return target

    def download_path(self, workspace_id: str, stored_relpath: str) -> Path:
        return self._files.path(workspace_id, stored_relpath)

    def delete(self, workspace_id: str, relpath: str) -> None:
        self._files.delete_derived(workspace_id, relpath)

    def temp_for(self, target: Path) -> Path:
        return export_temp_path(target)

    def publish(
        self, staged: Path, target: Path, expected_sha256: str, *, overwrite: bool, temp: Path
    ) -> bool:
        replaced = False
        try:
            with staged.open("rb") as fin, temp.open("xb") as fout:
                while chunk := fin.read(1024 * 1024):
                    self._write_chunk(fout, chunk)
                fout.flush()
                os.fsync(fout.fileno())
            if sha256_of(temp) != expected_sha256:
                raise ExportVerificationFailedError(
                    "export verification failed", {"check": "published_copy_sha256"}
                )
            if overwrite:
                replaced = target.exists()
                temp.replace(target)
            elif os.name == "posix":
                os.link(temp, target)  # FileExistsError if the name was taken meanwhile
                temp.unlink()
            else:  # pragma: no cover - Windows: rename refuses an existing target
                temp.rename(target)
            fsync_directory(target.parent)
        finally:
            with contextlib.suppress(FileNotFoundError):
                temp.unlink()
        return replaced

    @staticmethod
    def _write_chunk(fh: BinaryIO, chunk: bytes) -> None:
        """One write into the export folder (tests inject disk-full / power-cut failures here)."""
        fh.write(chunk)

    def prepare_folder(self, folder: Path) -> Path:
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ExportTargetError("export folder cannot be created", {"reason": "cannot_create"}) from exc
        if not folder.is_dir():
            raise ExportTargetError("export folder is not a folder", {"reason": "not_a_folder"})
        probe = folder / f".dataguard-write-test-{secrets.token_hex(4)}.tmp"
        try:
            with probe.open("xb") as fh:
                fh.write(b"ok")
        except OSError as exc:
            raise ExportTargetError("export folder is not writable", {"reason": "not_writable"}) from exc
        finally:
            with contextlib.suppress(OSError):
                probe.unlink()
        return folder.resolve()
