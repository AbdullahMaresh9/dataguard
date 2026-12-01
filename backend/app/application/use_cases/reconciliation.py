"""Reconciliation of two sheets (FR-08) on top of a completed two-file matching run.

The session lists, per category, the matched pairs (identical / similar with differences / missing
fields / conflict / possible duplicate) and the records found in one sheet only. Every item shows
the current values of both records with a per-field state (equal / different / missing), so the
UI can render a side-by-side cell diff with colour *and* symbol (FR-08.04). Applying an item is a
``reconcile_apply`` operation (OperationService), always previewed and approved first.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.domain.entities.files import Worksheet
from app.domain.entities.quality import RunStatus
from app.domain.entities.reconciliation import (
    ItemFilter,
    ItemStatus,
    ReconciliationSession,
    ReconItem,
    ReconItemView,
)
from app.domain.errors import RunNotReadyError, ValidationFailedError
from app.domain.interfaces.files import FileRepository
from app.domain.interfaces.matching import MatchingRepository
from app.domain.interfaces.ports import Page, PageRequest
from app.domain.interfaces.reconciliation import ReconciliationRepository
from app.domain.rules.reconcile import FieldPair, diff, field_pairs


def sheet_field_pairs(
    files: FileRepository,
    workspace_id: str,
    left_ws: str,
    right_ws: str,
    mapped: Sequence[tuple[int, int]],
) -> tuple[FieldPair, ...]:
    """Columns compared between a record of ``left_ws`` and one of ``right_ws``: every column of
    one sheet, or the profile's mapped columns plus equal headers across two sheets."""
    left = {c.col_index: c.header for c in files.columns(workspace_id, left_ws)}
    right = (
        left
        if left_ws == right_ws
        else {c.col_index: c.header for c in files.columns(workspace_id, right_ws)}
    )
    return field_pairs(left, right, left_ws == right_ws, mapped)


def _first_data_row(sheet: Worksheet) -> int:
    if sheet.header_row:
        return sheet.header_row + 1
    return sheet.data_first_row or 1


class ReconciliationService:
    def __init__(
        self, files: FileRepository, matching: MatchingRepository, repo: ReconciliationRepository
    ) -> None:
        self._files = files
        self._matching = matching
        self._repo = repo

    def create_session(self, workspace_id: str, run_id: str) -> ReconciliationSession:
        existing = self._repo.session_for_run(workspace_id, run_id)
        if existing is not None:
            return existing
        run = self._matching.get_run(workspace_id, run_id)
        if run.status is not RunStatus.COMPLETED:
            raise RunNotReadyError(
                "reconciliation needs the current completed run",
                {"runId": run_id, "status": run.status.value},
            )
        if not run.target_worksheet_id:
            raise ValidationFailedError(
                "reconciliation compares two sheets: run the matching against a target sheet",
                {"field": "runId", "reason": "single_sheet_run"},
            )
        source = self._files.worksheet(workspace_id, run.source_worksheet_id)
        target = self._files.worksheet(workspace_id, run.target_worksheet_id)
        pairs = sheet_field_pairs(self._files, workspace_id, source.id, target.id, run.field_map)
        return self._repo.create_session(
            workspace_id, run_id, pairs, (_first_data_row(source), _first_data_row(target))
        )

    def session_for_run(self, workspace_id: str, run_id: str) -> ReconciliationSession | None:
        return self._repo.session_for_run(workspace_id, run_id)

    def get_session(self, workspace_id: str, session_id: str) -> ReconciliationSession:
        return self._repo.get_session(workspace_id, session_id)

    def items(
        self, workspace_id: str, session_id: str, f: ItemFilter, page: PageRequest
    ) -> Page[ReconItemView]:
        session = self._repo.get_session(workspace_id, session_id)
        found, records = self._repo.list_items(workspace_id, session_id, f, page)
        views: list[ReconItemView] = []
        for it in found.items:
            left = records.get(it.left_uid) if it.left_uid else None
            right = records.get(it.right_uid) if it.right_uid else None
            states = (
                tuple(diff(session.fields, left.values, right.values))
                if left is not None and right is not None
                else ()
            )
            views.append(ReconItemView(it, left, right, states))
        return Page(views, found.next_cursor)

    def set_item_status(
        self, workspace_id: str, item_id: str, status: ItemStatus, reason: str | None
    ) -> ReconItem:
        if status not in (ItemStatus.OPEN, ItemStatus.SKIPPED):
            raise ValidationFailedError("status must be open or skipped", {"field": "status"})
        return self._repo.set_item_status(workspace_id, item_id, status, (reason or "").strip()[:500] or None)
