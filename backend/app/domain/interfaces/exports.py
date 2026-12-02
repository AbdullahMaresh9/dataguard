"""Ports for exports (FR-12): job rows, verified artifact production, publishing, settings."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from app.domain.entities.export import ExportArtifact, ExportJob, ExportSource, ExportStatus


class ExportRepository(Protocol):
    def source(self, workspace_id: str, file_id: str) -> ExportSource:
        """Current saved version of a file (raises FileNotEditableError when there is none)."""
        ...

    def create(self, workspace_id: str, job: ExportJob, params: dict[str, Any]) -> ExportJob: ...

    def get(self, workspace_id: str, export_id: str) -> ExportJob: ...

    def list_jobs(self, workspace_id: str, file_id: str | None, limit: int) -> list[ExportJob]: ...

    def set_status(
        self, workspace_id: str, export_id: str, status: ExportStatus, *, temp_relpath: str | None = None
    ) -> None: ...

    def set_job(self, workspace_id: str, export_id: str, job_id: str) -> None: ...

    def complete(
        self,
        workspace_id: str,
        export_id: str,
        artifact: ExportArtifact,
        *,
        stored_relpath: str | None,
        target_path: str | None,
        overwritten: bool,
    ) -> ExportJob:
        """Mark completed and append ``export.completed`` in the same transaction."""
        ...

    def fail(self, workspace_id: str, export_id: str, error: dict[str, Any]) -> None:
        """Mark failed and append ``export.failed`` in the same transaction."""
        ...

    def stale_downloads(self, workspace_id: str, keep: int) -> list[tuple[str, str]]:
        """``(export_id, stored_relpath)`` of completed downloads beyond the newest ``keep``."""
        ...

    def mark_purged(self, workspace_id: str, export_id: str) -> None: ...


class ExportWriter(Protocol):
    """Produces the export file in staging and verifies it independently of the producer."""

    def copy_verified(
        self,
        source: Path,
        staged: Path,
        fmt: str,
        expected_sha256: str,
        expected_manifest: dict[str, Any] | None,
    ) -> ExportArtifact: ...

    def convert_xls_verified(self, source: Path, staged: Path) -> ExportArtifact: ...


class ExportFiles(Protocol):
    """Filesystem side of an export: staging inside the workspace, publishing outside it."""

    def staging_path(self, workspace_id: str, export_id: str, ext: str) -> tuple[str, Path]: ...

    def store_download(self, workspace_id: str, staged_relpath: str, export_id: str, ext: str) -> str:
        """Move a verified staged file to ``exports/`` (inside the workspace); returns its relpath."""
        ...

    def download_path(self, workspace_id: str, stored_relpath: str) -> Path: ...

    def temp_for(self, target: Path) -> Path:
        """Temp file name next to ``target`` (recorded before publishing, for crash recovery)."""
        ...

    def publish(
        self, staged: Path, target: Path, expected_sha256: str, *, overwrite: bool, temp: Path
    ) -> bool:
        """Copy to ``temp`` (next to ``target``) → fsync → re-hash → atomic rename.

        Without ``overwrite`` an existing target is never replaced (FileExistsError). Returns True
        when an existing file was replaced. On any failure no partial file is left (TEST P)."""
        ...

    def delete(self, workspace_id: str, relpath: str) -> None: ...

    def prepare_folder(self, folder: Path) -> Path:
        """Create the folder if needed and check that it is a writable directory."""
        ...


class AppSettingsStore(Protocol):
    def get(self, key: str) -> Any | None: ...

    def set(self, key: str, value: Any | None) -> None: ...
