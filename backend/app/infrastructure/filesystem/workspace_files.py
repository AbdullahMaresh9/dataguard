"""Workspace folder layout (ARCHITECTURE.md §6, ADR-004/037)::

<workspace>/vault/originals/<sha256>.<ext>    immutable copies of uploads (read-only)
<workspace>/versions/<file_id>/v0001.<ext>    current version of each file (one kept, ADR-037)
<workspace>/manifests/<version_id>.json.gz    structural manifest (hashes only, no cell text)
<workspace>/staging/                          temporary files of an in-flight save/import
<workspace>/exports/<export_id>.<ext>         verified copies offered for download (newest kept)
"""

from __future__ import annotations

import contextlib
import gzip
import json
import os
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from app.domain.errors import IntegrityViolationError, ValidationFailedError
from app.domain.interfaces.files import StoredUpload
from app.infrastructure.filesystem.atomic import atomic_write_bytes, fsync_directory, sha256_of, temp_path_for
from app.infrastructure.filesystem.vault import FileVault, StagedUpload

DERIVED_DIRS = ("versions", "manifests", "staging", "exports")


class LocalWorkspaceFiles:
    def __init__(self, root_of: Callable[[str], Path]) -> None:
        self._root_of = root_of

    def _root(self, workspace_id: str) -> Path:
        return self._root_of(workspace_id).resolve()

    def path(self, workspace_id: str, relpath: str) -> Path:
        root = self._root(workspace_id)
        path = (root / relpath).resolve()
        if not path.is_relative_to(root):
            raise ValidationFailedError("path escapes the workspace", {"relpath": relpath})
        return path

    def stage_upload(self, workspace_id: str, chunks: Iterable[bytes], max_bytes: int) -> StoredUpload:
        root = self._root(workspace_id)
        staged = FileVault(root).stage(chunks, max_bytes=max_bytes)
        return StoredUpload(
            sha256=staged.sha256, size=staged.size, relpath=staged.path.relative_to(root).as_posix()
        )

    def _staged(self, workspace_id: str, staged: StoredUpload) -> StagedUpload:
        return StagedUpload(
            path=self._derived(workspace_id, staged.relpath), sha256=staged.sha256, size=staged.size
        )

    def vault_upload(self, workspace_id: str, staged: StoredUpload, ext: str) -> StoredUpload:
        stored = FileVault(self._root(workspace_id)).commit(self._staged(workspace_id, staged), ext)
        return StoredUpload(sha256=stored.sha256, size=stored.size, relpath=stored.relpath)

    def discard_upload(self, workspace_id: str, staged: StoredUpload) -> None:
        FileVault.discard(self._staged(workspace_id, staged))

    def copy_to_version(self, workspace_id: str, source_relpath: str, target_relpath: str) -> StoredUpload:
        src = self.path(workspace_id, source_relpath)
        dst = self._derived(workspace_id, target_relpath)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = temp_path_for(dst)
        try:
            with src.open("rb") as fin, tmp.open("xb") as fout:
                while chunk := fin.read(1024 * 1024):
                    fout.write(chunk)
                fout.flush()
                os.fsync(fout.fileno())
            sha = sha256_of(tmp)
            if sha != sha256_of(src):
                raise IntegrityViolationError("version copy does not match its source")
            tmp.replace(dst)
            fsync_directory(dst.parent)
        finally:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()
        return StoredUpload(sha256=sha, size=dst.stat().st_size, relpath=target_relpath)

    def staging_relpath(self, save_id: str, ext: str) -> str:
        return f"staging/{save_id}.{ext}.tmp"

    def promote(self, workspace_id: str, staged_relpath: str, target_relpath: str) -> None:
        src = self._derived(workspace_id, staged_relpath)
        dst = self._derived(workspace_id, target_relpath)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            raise IntegrityViolationError("version file already exists", {"relpath": target_relpath})
        src.replace(dst)
        fsync_directory(dst.parent)

    def write_manifest(self, workspace_id: str, version_id: str, manifest: dict[str, Any]) -> tuple[str, str]:
        relpath = f"manifests/{version_id}.json.gz"
        data = gzip.compress(json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode(), mtime=0)
        written = atomic_write_bytes(self._derived(workspace_id, relpath), data)
        return relpath, written.sha256

    def read_manifest(self, workspace_id: str, relpath: str) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(gzip.decompress(self._derived(workspace_id, relpath).read_bytes()))
        return data

    def delete_derived(self, workspace_id: str, relpath: str) -> None:
        with contextlib.suppress(FileNotFoundError):
            self._derived(workspace_id, relpath).unlink()

    def sha256(self, workspace_id: str, relpath: str) -> str:
        return sha256_of(self.path(workspace_id, relpath))

    def _derived(self, workspace_id: str, relpath: str) -> Path:
        path = self.path(workspace_id, relpath)
        root = self._root(workspace_id)
        if not any(path.is_relative_to(root / d) for d in DERIVED_DIRS):
            raise ValidationFailedError("not a derived-file path", {"relpath": relpath})
        return path
