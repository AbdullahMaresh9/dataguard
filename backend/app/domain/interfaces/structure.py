"""Ports for whole-row/column deletion (structural edit, ADR-036 amended)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.domain.entities.files import VersionInfo
from app.domain.entities.inspection import InspectionResult
from app.domain.entities.structure import (
    Axis,
    RemovedPreview,
    StructureEditInfo,
    StructureReport,
    StructureSpec,
)


@dataclass(frozen=True, slots=True)
class StructureCommit:
    save_id: str
    file_id: str
    worksheet_id: str
    axis: Axis
    indexes: tuple[int, ...]
    new_version_id: str
    new_version_no: int
    relpath: str
    sha256: str
    size: int
    verification: dict[str, Any]
    manifest_relpath: str
    manifest_sha256: str
    inspection: InspectionResult
    report: dict[str, Any]
    base_relpath: str


@dataclass(frozen=True, slots=True)
class StructureUndoCommit:
    edit_id: str
    save_id: str
    file_id: str
    new_version_id: str
    new_version_no: int
    relpath: str
    sha256: str
    size: int
    manifest_relpath: str
    manifest_sha256: str
    inspection: InspectionResult


class StructureRepository(Protocol):
    def removed_preview(
        self, workspace_id: str, worksheet_id: str, axis: Axis, indexes: tuple[int, ...], limit: int
    ) -> RemovedPreview: ...

    def begin_structure(
        self, workspace_id: str, file_id: str, save_id: str, base_version_id: str, staged: str
    ) -> None:
        """Open a save journal (kind ``save``); refuses while the file has unsaved changes."""
        ...

    def commit_structure(self, workspace_id: str, commit: StructureCommit) -> tuple[VersionInfo, list[str]]:
        """New version + records renumbered/soft-deleted (or columns removed) in one transaction.
        Returns the version and relpaths of version files that are no longer needed."""
        ...

    def last_edit(self, workspace_id: str, file_id: str) -> StructureEditInfo | None: ...

    def get_edit(self, workspace_id: str, edit_id: str) -> tuple[StructureEditInfo, str, str]:
        """The edit, the relpath and sha256 (empty once purged) of the version it was made from."""
        ...

    def commit_undo(
        self, workspace_id: str, commit: StructureUndoCommit
    ) -> tuple[VersionInfo, list[str]]: ...


class StructureWriter(Protocol):
    def plan(self, path: Path, fmt: str, spec: StructureSpec) -> StructureReport: ...

    def write(
        self, base: Path, staged: Path, fmt: str, spec: StructureSpec
    ) -> tuple[StructureReport, dict[str, Any], str, int]:
        """Write + verify; returns (report, verification, sha256, size)."""
        ...
