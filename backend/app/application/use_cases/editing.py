"""Grid editor use cases: views (server-side sort/filter/search), locate, search, undo/redo
(API_CONTRACTS.md §6, §11; ADR-014, ADR-037)."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.entities.editing import (
    HistoryState,
    HistoryStepResult,
    LocateResult,
    SearchHit,
    ViewInfo,
    ViewSpec,
)
from app.domain.entities.operations import RecordView
from app.domain.errors import NotFoundError, PreconditionRequiredError, ValidationFailedError
from app.domain.interfaces.editing import EditRepository
from app.domain.interfaces.files import FileRepository
from app.domain.rules.view import cell_matches, fts_query, validate_spec
from app.domain.value_objects.cell import cell_ref, split_ref

MAX_VIEW_BLOCK = 500
MAX_SEARCH_HITS = 200


@dataclass(frozen=True, slots=True)
class ViewBlock:
    view: ViewInfo
    start: int
    end: int
    rows: list[RecordView]


@dataclass(frozen=True, slots=True)
class SearchPage:
    hits: list[SearchHit]
    next_after_row: int | None  # pass as ``afterRow`` to continue; None = no more matches


class GridService:
    def __init__(self, files: FileRepository, edits: EditRepository) -> None:
        self._files = files
        self._edits = edits

    def _date1904(self, workspace_id: str, file_id: str) -> bool:
        try:
            _v, _rel, summary = self._files.manifest_info(workspace_id, file_id)
        except NotFoundError:  # not analysed yet: no date system to apply
            return False
        return bool(summary.get("date1904"))

    def create_view(self, workspace_id: str, worksheet_id: str, spec: ViewSpec) -> ViewInfo:
        sheet = self._files.worksheet(workspace_id, worksheet_id)
        date1904 = self._date1904(workspace_id, sheet.file_id)
        validate_spec(spec, sheet.max_col, date1904)
        return self._edits.create_view(workspace_id, worksheet_id, spec, date1904)

    def view_rows(
        self, workspace_id: str, worksheet_id: str, view_id: str, start: int, end: int
    ) -> ViewBlock:
        if start < 0 or end <= start:
            raise ValidationFailedError("invalid position range", {"field": "start"})
        view = self._edits.get_view(workspace_id, view_id)
        if view.worksheet_id != worksheet_id:
            raise ValidationFailedError("view belongs to another worksheet", {"field": "viewId"})
        end = min(end, start + MAX_VIEW_BLOCK, view.row_count)
        rows = self._edits.view_rows(workspace_id, view, start, end) if end > start else []
        return ViewBlock(view=view, start=start, end=max(end, start), rows=rows)

    def locate(self, workspace_id: str, worksheet_id: str, ref: str, view_id: str | None) -> LocateResult:
        try:
            row, col = split_ref(ref.strip().upper())
        except ValueError as exc:
            raise ValidationFailedError("invalid cell reference", {"field": "ref"}) from exc
        sheet = self._files.worksheet(workspace_id, worksheet_id)
        if not (1 <= row <= 1_048_576 and 1 <= col <= 16_384):
            raise ValidationFailedError("invalid cell reference", {"field": "ref"})
        view = self._edits.get_view(workspace_id, view_id) if view_id else None
        if view is not None and view.worksheet_id != sheet.id:
            raise ValidationFailedError("view belongs to another worksheet", {"field": "viewId"})
        return self._edits.locate(workspace_id, worksheet_id, row, col, view)

    def search(
        self, workspace_id: str, worksheet_id: str, query: str, after_row: int, limit: int
    ) -> SearchPage:
        fts = fts_query(query) if len(query) <= 200 else None
        if fts is None:
            raise ValidationFailedError("empty search", {"field": "q"})
        self._files.worksheet(workspace_id, worksheet_id)
        limit = max(1, min(limit, MAX_SEARCH_HITS))
        hits: list[SearchHit] = []
        cursor = after_row
        while len(hits) < limit:
            records = self._edits.search_records(workspace_id, worksheet_id, fts, cursor, 100)
            if not records:
                return SearchPage(hits, None)
            for rec in records:
                cursor = rec.row
                for i, cell in enumerate(rec.current):
                    if cell_matches(cell, query):
                        text = (
                            cell.cached.raw
                            if cell and cell.t == "f" and cell.cached
                            else (cell.raw if cell else "")
                        )
                        hits.append(SearchHit(rec.uid, rec.row, i + 1, cell_ref(rec.row, i + 1), text[:200]))
                if len(hits) >= limit:
                    return SearchPage(hits, cursor)
            if len(records) < 100:
                return SearchPage(hits, None)
        return SearchPage(hits, cursor)


class HistoryService:
    def __init__(self, edits: EditRepository) -> None:
        self._edits = edits

    def history(self, workspace_id: str) -> HistoryState:
        return self._edits.history(workspace_id)

    def undo(self, workspace_id: str, expected_revision: int | None) -> HistoryStepResult:
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        return self._edits.undo(workspace_id, expected_revision)

    def redo(self, workspace_id: str, expected_revision: int | None) -> HistoryStepResult:
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        return self._edits.redo(workspace_id, expected_revision)
