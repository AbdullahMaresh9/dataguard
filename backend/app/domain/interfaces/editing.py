"""Ports for the grid editor: views, search, undo/redo and restore-original (Phase 4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from app.domain.entities.editing import HistoryState, HistoryStepResult, LocateResult, ViewInfo, ViewSpec
from app.domain.entities.files import VersionInfo
from app.domain.entities.inspection import InspectionResult
from app.domain.entities.operations import RecordView


@dataclass(frozen=True, slots=True)
class RestoreCommit:
    save_id: str
    file_id: str
    new_version_id: str
    new_version_no: int
    relpath: str
    sha256: str
    size: int
    verification: dict[str, Any]
    manifest_relpath: str
    manifest_sha256: str
    inspection: InspectionResult
    reason: str | None


class EditRepository(Protocol):
    def create_view(
        self, workspace_id: str, worksheet_id: str, spec: ViewSpec, date1904: bool
    ) -> ViewInfo: ...

    def get_view(self, workspace_id: str, view_id: str) -> ViewInfo: ...

    def view_rows(self, workspace_id: str, view: ViewInfo, start: int, end: int) -> list[RecordView]: ...

    def locate(
        self, workspace_id: str, worksheet_id: str, row: int, col: int, view: ViewInfo | None
    ) -> LocateResult: ...

    def search_records(
        self, workspace_id: str, worksheet_id: str, fts: str, after_row: int, limit: int
    ) -> list[RecordView]: ...

    def history(self, workspace_id: str, limit: int = ...) -> HistoryState: ...

    def undo(self, workspace_id: str, expected_revision: int) -> HistoryStepResult: ...

    def redo(self, workspace_id: str, expected_revision: int) -> HistoryStepResult: ...

    def begin_restore(
        self, workspace_id: str, file_id: str, save_id: str, base_version_id: str, staged: str
    ) -> None: ...

    def commit_restore(self, workspace_id: str, commit: RestoreCommit) -> VersionInfo: ...

    def edited_cell_count(self, workspace_id: str, file_id: str) -> int: ...
