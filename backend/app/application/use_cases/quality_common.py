"""Shared pieces of the cleaning and validation services: run scope, rule targets, row scanning,
and the canonical-field / column-mapping service (FR-05.01, Phase 5 "ربط الأعمدة بالحقول الموحدة")."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from app.domain.entities.files import FileStatus, SourceFile, Worksheet, WorksheetColumn
from app.domain.entities.job import Job
from app.domain.entities.operations import RecordView
from app.domain.entities.quality import (
    CanonicalField,
    ColumnMapping,
    QualityRun,
    RuleTarget,
    RunScope,
    RunStatus,
    SemanticType,
)
from app.domain.errors import JobCancelledError, NotFoundError, ValidationFailedError
from app.domain.interfaces.files import FileRepository
from app.domain.interfaces.ports import JobContext, JobRunner, PageRequest
from app.domain.interfaces.quality import QualityRepository

READY_STATUSES = (FileStatus.ANALYZED, FileStatus.HAS_ISSUES, FileStatus.PROCESSED)
SCAN_BATCH = 2_000
RESULT_BATCH = 5_000
MAX_STORED_RESULTS = 200_000  # per run; beyond this results are counted, not stored
MAX_NAME = 120
MAX_DESCRIPTION = 1_000
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


@dataclass(frozen=True, slots=True)
class SheetTarget:
    file: SourceFile
    sheet: Worksheet
    columns: tuple[WorksheetColumn, ...]
    mappings: dict[str, int]  # field id -> column index

    def data_columns(self) -> list[int]:
        """Columns with a header or with data (``all columns`` for sheet-wide rules)."""
        cols = [c.col_index for c in self.columns if c.header or c.non_empty]
        return cols or list(range(1, self.sheet.max_col + 1))

    def resolve(self, target: RuleTarget, sheet_wide: bool) -> list[int]:
        if target.column is not None:
            return [target.column.col] if target.column.worksheet_id == self.sheet.id else []
        if target.field_id is not None:
            col = self.mappings.get(target.field_id)
            return [col] if col is not None else []
        return self.data_columns() if sheet_wide else []

    @property
    def first_data_row(self) -> int:
        if self.sheet.header_row:
            return self.sheet.header_row + 1
        return self.sheet.data_first_row or 1


def check_name(name: str, description: str | None) -> tuple[str, str | None]:
    clean = " ".join(name.split())
    if not 1 <= len(clean) <= MAX_NAME:
        raise ValidationFailedError("name must be 1..120 characters", {"field": "name"})
    if description is not None and len(description) > MAX_DESCRIPTION:
        raise ValidationFailedError("description too long", {"field": "description"})
    return clean, (description.strip() or None) if description else None


class ScopeResolver:
    def __init__(self, files: FileRepository, quality: QualityRepository) -> None:
        self._files = files
        self._quality = quality

    def resolve(self, workspace_id: str, scope: RunScope) -> list[SheetTarget]:
        """Every worksheet in scope of analysed (not removed) files; an empty scope = all files."""
        files: dict[str, SourceFile] = {}
        if scope.file_ids or not scope.worksheet_ids:
            wanted = set(scope.file_ids)
            cursor: str | None = None
            while True:
                page = self._files.list_files(workspace_id, None, PageRequest(limit=500, cursor=cursor))
                for f in page.items:
                    if (not wanted or f.id in wanted) and f.status in READY_STATUSES:
                        files[f.id] = f
                if page.next_cursor is None:
                    break
                cursor = page.next_cursor
            missing = [fid for fid in scope.file_ids if fid not in files]
            if missing:
                raise NotFoundError("file not found or not analysed", {"fileId": missing[0]})
        sheets: list[Worksheet] = []
        for f in files.values():
            sheets.extend(self._files.worksheets(workspace_id, f.id))
        for wid in scope.worksheet_ids:
            if all(s.id != wid for s in sheets):
                sheet = self._files.worksheet(workspace_id, wid)
                file = self._files.get_file(workspace_id, sheet.file_id)
                if file.status not in READY_STATUSES:
                    raise NotFoundError("file not found or not analysed", {"fileId": file.id})
                files[file.id] = file
                sheets.append(sheet)
        if scope.worksheet_ids and not scope.file_ids:
            sheets = [s for s in sheets if s.id in set(scope.worksheet_ids)]
        mappings = self._quality.list_mappings(workspace_id)
        out: list[SheetTarget] = []
        for sheet in sorted(sheets, key=lambda s: (s.file_id, s.index)):
            if sheet.record_count == 0:
                continue
            out.append(
                SheetTarget(
                    file=files[sheet.file_id],
                    sheet=sheet,
                    columns=tuple(self._files.columns(workspace_id, sheet.id)),
                    mappings={m.field_id: m.col for m in mappings if m.worksheet_id == sheet.id},
                )
            )
        if not out:
            raise ValidationFailedError(
                "nothing to check in this scope", {"field": "scope", "reason": "empty"}
            )
        return out


def scan_rows(files: FileRepository, workspace_id: str, target: SheetTarget) -> Iterator[list[RecordView]]:
    """Data rows of a sheet in batches; header rows and fully empty rows are skipped."""
    start = target.first_data_row
    while True:
        batch = files.rows(workspace_id, target.sheet.id, start, SCAN_BATCH)
        if not batch:
            return
        yield [r for r in batch if any(c is not None and not c.is_empty for c in r.current)]
        start = batch[-1].row + 1


def run_job(
    jobs: JobRunner,
    quality: QualityRepository,
    workspace_id: str,
    kind: str,
    run: QualityRun,
    body: Callable[[JobContext], dict[str, Any]],
) -> Job:
    """Submit a run as a cancellable job; the run row follows the job's outcome."""

    def fn(ctx: JobContext) -> dict[str, Any]:
        quality.start_run(workspace_id, kind, run.id)
        try:
            stats = body(ctx)
        except JobCancelledError:
            quality.finish_run(workspace_id, kind, run.id, RunStatus.CANCELLED, {})
            raise
        except BaseException as exc:
            quality.finish_run(workspace_id, kind, run.id, RunStatus.FAILED, {"error": type(exc).__name__})
            raise
        quality.finish_run(workspace_id, kind, run.id, RunStatus.COMPLETED, stats)
        return {"runId": run.id, **{k: v for k, v in stats.items() if isinstance(v, int | bool | str)}}

    job = jobs.submit(workspace_id, f"{kind}_run", fn, cancellable=True)
    quality.set_run_job(workspace_id, kind, run.id, job.id)
    return job


class FieldService:
    """Canonical fields and the mapping of worksheet columns to them."""

    def __init__(self, files: FileRepository, quality: QualityRepository) -> None:
        self._files = files
        self._quality = quality

    def list_fields(self, workspace_id: str) -> list[CanonicalField]:
        return self._quality.list_fields(workspace_id)

    def create_field(
        self, workspace_id: str, key: str, label_ar: str, label_en: str | None, semantic_type: str
    ) -> CanonicalField:
        if not _KEY.match(key):
            raise ValidationFailedError("key must be lower_snake_case", {"field": "key"})
        label, _ = check_name(label_ar, None)
        try:
            semantic = SemanticType(semantic_type)
        except ValueError as exc:
            raise ValidationFailedError("unknown semantic type", {"field": "semanticType"}) from exc
        return self._quality.create_field(
            workspace_id, key, label, (label_en or "").strip() or None, semantic
        )

    def delete_field(self, workspace_id: str, field_id: str) -> None:
        self._quality.delete_field(workspace_id, field_id)

    def mappings(self, workspace_id: str, worksheet_id: str | None) -> list[ColumnMapping]:
        return self._quality.list_mappings(workspace_id, worksheet_id)

    def set_mappings(
        self, workspace_id: str, worksheet_id: str, mappings: Sequence[tuple[int, str, str]]
    ) -> list[ColumnMapping]:
        sheet = self._files.worksheet(workspace_id, worksheet_id)
        for col, _field, method in mappings:
            if not 1 <= col <= max(sheet.max_col, 1):
                raise ValidationFailedError("column outside the sheet", {"field": "col", "col": col})
            if method not in ("manual", "suggested_accepted"):
                raise ValidationFailedError("unknown mapping method", {"field": "method"})
        return self._quality.set_mappings(workspace_id, worksheet_id, mappings)
