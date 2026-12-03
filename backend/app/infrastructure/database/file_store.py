"""SQLite implementation of ``FileRepository`` (DATABASE.md §4.1, §4.2, §4.6, §5).

Every state change runs inside one ``SqliteDatabase.write()`` transaction together with its audit
entry and the workspace revision bump (optimistic concurrency, If-Match).
"""

from __future__ import annotations

import hmac
import json
from collections.abc import Callable, Sequence
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, insert, select, update
from sqlalchemy.orm import Session

from app.domain.entities.audit import AuditEvent, AuditResult
from app.domain.entities.files import (
    Compatibility,
    FileFormat,
    FileStatus,
    SourceFile,
    VersionInfo,
    Worksheet,
    WorksheetColumn,
)
from app.domain.entities.inspection import SheetInfo
from app.domain.entities.operations import (
    NewOperation,
    NewOperationItem,
    Operation,
    OperationFilter,
    PendingItem,
    RecordView,
)
from app.domain.errors import (
    ConcurrencyConflictError,
    ConfirmationMismatchError,
    FileNotEditableError,
    NotFoundError,
    SaveInProgressError,
    ValidationFailedError,
)
from app.domain.interfaces.files import (
    ColumnStats,
    ImportCompletion,
    NewRecord,
    NewSourceFile,
    SaveCommit,
    SaveContext,
)
from app.domain.interfaces.ports import Page, PageRequest
from app.domain.rules.search import search_text
from app.domain.value_objects.cell import CellValue, cell_from_dict, cell_ref, cell_to_dict, column_letter
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database.audit_store import append_audit, append_audit_many
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.models.exports import ExportJobRow
from app.infrastructure.database.models.files import (
    ImportHistoryRow,
    OperationItemRow,
    OperationRow,
    RecordRow,
    SaveJournalRow,
    SourceFileRow,
    WorkbookManifestRow,
    WorkbookVersionRow,
    WorkingCopyRow,
    WorksheetColumnRow,
    WorksheetRow,
)
from app.infrastructure.database.models.matching import (
    MatchCandidateRow,
    MatchGroupRow,
    MatchingProfileRow,
    MatchingRunRow,
    ReconciliationItemRow,
    ReconciliationSessionRow,
)
from app.infrastructure.database.models.quality import (
    CanonicalFieldRow,
    CleaningProfileRow,
    CleaningProposalRow,
    CleaningRunRow,
    ValidationIssueRow,
    ValidationProfileRow,
    ValidationRuleRow,
    ValidationRunRow,
)
from app.infrastructure.database.models.workspace import WorkspaceRow
from app.infrastructure.database.quality_links import link_proposals, resolve_issues
from app.infrastructure.database.reconciliation_links import link_items, link_merge


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def rowcount(result: Any) -> int:
    """Rows affected by an UPDATE/INSERT … SELECT (``CursorResult.rowcount``)."""
    return int(cast("CursorResult[Any]", result).rowcount or 0)


def _bump(s: Session) -> int:
    ws = s.execute(select(WorkspaceRow)).scalar_one()
    ws.revision += 1
    return ws.revision


def _check_revision(s: Session, expected: int) -> None:
    current = s.execute(select(WorkspaceRow.revision)).scalar_one()
    if current != expected:
        raise ConcurrencyConflictError(current)


def _cells(text: str) -> tuple[CellValue | None, ...]:
    return tuple(cell_from_dict(c) if c is not None else None for c in json.loads(text))


def _history(s: Session, file_id: str, action: str, sha: str, detail: dict[str, Any] | None = None) -> None:
    s.add(
        ImportHistoryRow(
            id=new_id(),
            source_file_id=file_id,
            action=action,
            sha256=sha,
            detail_json=dumps(detail) if detail else None,
            at=utc_now_iso(),
        )
    )


_LOCATE: dict[str, Any] = {
    "file": SourceFileRow,
    "worksheet": WorksheetRow,
    "save": SaveJournalRow,
    "operation": OperationRow,
    "validation_profile": ValidationProfileRow,
    "validation_rule": ValidationRuleRow,
    "validation_run": ValidationRunRow,
    "validation_issue": ValidationIssueRow,
    "cleaning_profile": CleaningProfileRow,
    "cleaning_run": CleaningRunRow,
    "cleaning_proposal": CleaningProposalRow,
    "canonical_field": CanonicalFieldRow,
    "matching_profile": MatchingProfileRow,
    "matching_run": MatchingRunRow,
    "match_group": MatchGroupRow,
    "match_candidate": MatchCandidateRow,
    "reconciliation_session": ReconciliationSessionRow,
    "reconciliation_item": ReconciliationItemRow,
    "export": ExportJobRow,
}


class SqliteFileRepository:
    def __init__(self, db_for: Callable[[str], SqliteDatabase], opened_ids: Callable[[], list[str]]) -> None:
        self._db = db_for
        self._opened = opened_ids
        self._located: dict[tuple[str, str], str] = {}

    def locate(self, kind: str, entity_id: str) -> str:
        model = _LOCATE.get(kind)
        if model is None:
            raise ValueError(kind)
        cached = self._located.get((kind, entity_id))
        if cached is not None:
            return cached
        for ws_id in self._opened():
            with self._db(ws_id).read() as s:
                if s.get(model, entity_id) is not None:
                    self._located[(kind, entity_id)] = ws_id
                    return ws_id
        raise NotFoundError(f"{kind} not found", {f"{kind}Id": entity_id})

    # ================================================================== entities
    @staticmethod
    def _file(s: Session, row: SourceFileRow) -> SourceFile:
        version: VersionInfo | None = None
        wc = s.get(WorkingCopyRow, row.id)
        if wc is not None:
            v = s.get(WorkbookVersionRow, wc.current_version_id)
            if v is not None:
                version = VersionInfo(id=v.id, version_no=v.version_no, sha256=v.sha256, kind=v.kind)
        pending = s.execute(
            select(func.count())
            .select_from(OperationItemRow)
            .where(OperationItemRow.source_file_id == row.id, OperationItemRow.status == "applied")
        ).scalar_one()
        sheets = s.execute(
            select(func.count(), func.coalesce(func.sum(WorksheetRow.record_count), 0)).where(
                WorksheetRow.source_file_id == row.id
            )
        ).one()
        summary = json.loads(row.risk_summary_json) if row.risk_summary_json else {}
        return SourceFile(
            id=row.id,
            display_name=row.display_name,
            original_filename=row.original_filename,
            format=FileFormat(row.format),
            sha256=row.sha256,
            size_bytes=row.size_bytes,
            status=FileStatus(row.status),
            compatibility=Compatibility(row.compatibility) if row.compatibility else None,
            sheet_count=int(sheets[0]) if row.status in ("analyzed", "has_issues", "processed") else None,
            record_count=int(sheets[1]) if row.status in ("analyzed", "has_issues", "processed") else None,
            current_version=version,
            error=json.loads(row.error_json) if row.error_json else None,
            created_at=row.created_at,
            replaced_by_id=row.replaced_by_id,
            pending_changes=int(pending),
            warnings=tuple(summary.get("warnings", [])),
        )

    @staticmethod
    def _worksheet(row: WorksheetRow) -> Worksheet:
        return Worksheet(
            id=row.id,
            file_id=row.source_file_id,
            index=row.sheet_index,
            name=row.original_name,
            state=row.state,
            dimension=row.dimension_ref,
            max_row=row.max_row,
            max_col=row.max_col,
            header_row=row.header_row,
            data_first_row=row.data_first_row,
            data_last_row=row.data_last_row,
            is_rtl=bool(row.is_rtl),
            is_protected=bool(row.is_protected),
            editable=bool(row.editable),
            features={
                **json.loads(row.features_json),
                "kind": row.kind,
                "part": row.part_name,
                "notEditableReason": row.not_editable_reason,
            },
            record_count=row.record_count,
        )

    @staticmethod
    def _source(s: Session, file_id: str) -> SourceFileRow:
        row = s.get(SourceFileRow, file_id)
        if row is None:
            raise NotFoundError("file not found", {"fileId": file_id})
        return row

    # ================================================================== files
    def add_file(self, workspace_id: str, new: NewSourceFile) -> tuple[SourceFile, bool]:
        with self._db(workspace_id).write() as s:
            existing = s.execute(
                select(SourceFileRow).where(
                    SourceFileRow.sha256 == new.sha256, SourceFileRow.removed_at.is_(None)
                )
            ).scalar_one_or_none()
            if existing is not None:
                _history(
                    s, existing.id, "duplicate_detected", new.sha256, {"filename": new.original_filename}
                )
                append_audit(
                    s,
                    AuditEvent(
                        event_type="file.duplicate_detected",
                        source_file_id=existing.id,
                        new_value=new.original_filename,
                    ),
                )
                return self._file(s, existing), True
            row = SourceFileRow(
                id=new_id(),
                display_name=new.display_name,
                original_filename=new.original_filename,
                format=new.format.value,
                sha256=new.sha256,
                size_bytes=new.size_bytes,
                vault_relpath=new.vault_relpath,
                status=FileStatus.NEW.value,
                created_at=utc_now_iso(),
            )
            s.add(row)
            s.flush()
            _history(
                s, row.id, "import", new.sha256, {"filename": new.original_filename, "size": new.size_bytes}
            )
            append_audit(
                s, AuditEvent(event_type="file.imported", source_file_id=row.id, new_value=new.display_name)
            )
            _bump(s)
            return self._file(s, row), False

    def get_file(self, workspace_id: str, file_id: str) -> SourceFile:
        with self._db(workspace_id).read() as s:
            return self._file(s, self._source(s, file_id))

    def list_files(self, workspace_id: str, status: FileStatus | None, page: PageRequest) -> Page[SourceFile]:
        with self._db(workspace_id).read() as s:
            q = select(SourceFileRow).order_by(SourceFileRow.id)
            if status is not None:
                q = q.where(SourceFileRow.status == status.value)
            else:
                q = q.where(SourceFileRow.status != FileStatus.REMOVED.value)
            if page.cursor:
                q = q.where(SourceFileRow.id > page.cursor)
            rows = list(s.execute(q.limit(page.limit + 1)).scalars())
            more = len(rows) > page.limit
            rows = rows[: page.limit]
            return Page(items=[self._file(s, r) for r in rows], next_cursor=rows[-1].id if more else None)

    def remove_file(self, workspace_id: str, file_id: str, expected_revision: int) -> SourceFile:
        with self._db(workspace_id).write() as s:
            _check_revision(s, expected_revision)
            row = self._source(s, file_id)
            if row.status == FileStatus.REMOVED.value:
                return self._file(s, row)
            if row.status == FileStatus.ANALYZING.value:
                raise FileNotEditableError(
                    "file is being analysed", {"fileId": file_id, "reason": "analyzing"}
                )
            saving = s.execute(
                select(func.count())
                .select_from(SaveJournalRow)
                .where(
                    SaveJournalRow.source_file_id == file_id,
                    SaveJournalRow.state.in_(("writing", "verified")),
                )
            ).scalar_one()
            if saving:
                raise SaveInProgressError("file is being saved", {"fileId": file_id})
            row.status = FileStatus.REMOVED.value
            row.removed_at = utc_now_iso()
            _history(s, file_id, "remove", row.sha256)
            append_audit(
                s, AuditEvent(event_type="file.removed", source_file_id=file_id, old_value=row.display_name)
            )
            _bump(s)
            return self._file(s, row)

    def history(self, workspace_id: str, file_id: str) -> list[dict[str, Any]]:
        with self._db(workspace_id).read() as s:
            self._source(s, file_id)
            rows = s.execute(
                select(ImportHistoryRow)
                .where(ImportHistoryRow.source_file_id == file_id)
                .order_by(ImportHistoryRow.at, ImportHistoryRow.id)
            ).scalars()
            return [
                {
                    "id": r.id,
                    "action": r.action,
                    "sha256": r.sha256,
                    "at": r.at,
                    "detail": json.loads(r.detail_json) if r.detail_json else None,
                }
                for r in rows
            ]

    def file_options(self, workspace_id: str, file_id: str) -> dict[str, Any]:
        with self._db(workspace_id).read() as s:
            row = self._source(s, file_id)
            summary = json.loads(row.risk_summary_json) if row.risk_summary_json else {}
            options: dict[str, Any] = summary.get("options", {})
            return options

    def risk_details(self, workspace_id: str, file_id: str) -> list[dict[str, Any]]:
        with self._db(workspace_id).read() as s:
            row = self._source(s, file_id)
            summary = json.loads(row.risk_summary_json) if row.risk_summary_json else {}
            details: list[dict[str, Any]] = summary.get("flagDetails", [])
            return details

    def set_header_override(
        self,
        workspace_id: str,
        file_id: str,
        sheet_index: int,
        header_row: int | None,
        expected_revision: int,
    ) -> None:
        with self._db(workspace_id).write() as s:
            _check_revision(s, expected_revision)
            row = self._source(s, file_id)
            self._ensure_no_operations(s, file_id)
            summary = json.loads(row.risk_summary_json) if row.risk_summary_json else {}
            options = summary.setdefault("options", {})
            options.setdefault("headerRows", {})[str(sheet_index)] = header_row
            row.risk_summary_json = dumps(summary)
            _history(
                s, file_id, "reinspect", row.sha256, {"sheetIndex": sheet_index, "headerRow": header_row}
            )
            _bump(s)

    @staticmethod
    def _ensure_no_operations(s: Session, file_id: str) -> None:
        used = s.execute(
            select(func.count())
            .select_from(OperationItemRow)
            .where(OperationItemRow.source_file_id == file_id)
        ).scalar_one()
        if used:
            raise FileNotEditableError(
                "records of this file are referenced by operations",
                {"fileId": file_id, "reason": "has_operations"},
            )

    # ================================================================== import pipeline
    @staticmethod
    def _clear_extraction(s: Session, file_id: str) -> None:
        ws_ids = list(
            s.execute(select(WorksheetRow.id).where(WorksheetRow.source_file_id == file_id)).scalars()
        )
        if ws_ids:
            s.execute(delete(RecordRow).where(RecordRow.worksheet_id.in_(ws_ids)))
            s.execute(delete(WorksheetColumnRow).where(WorksheetColumnRow.worksheet_id.in_(ws_ids)))
            s.execute(delete(WorksheetRow).where(WorksheetRow.id.in_(ws_ids)))

    def begin_analysis(self, workspace_id: str, file_id: str) -> None:
        with self._db(workspace_id).write() as s:
            row = self._source(s, file_id)
            if row.status == FileStatus.REMOVED.value:
                raise FileNotEditableError("file was removed", {"fileId": file_id, "reason": "removed"})
            self._ensure_no_operations(s, file_id)
            self._clear_extraction(s, file_id)
            row.status = FileStatus.ANALYZING.value
            row.error_json = None

    def add_worksheet(self, workspace_id: str, file_id: str, sheet: SheetInfo) -> str:
        wid = new_id()
        with self._db(workspace_id).write() as s:
            s.add(
                WorksheetRow(
                    id=wid,
                    source_file_id=file_id,
                    sheet_index=sheet.index,
                    original_name=sheet.name,
                    kind=sheet.kind,
                    part_name=sheet.part,
                    state=sheet.state if sheet.state in ("visible", "hidden", "veryHidden") else "visible",
                    dimension_ref=None,
                    max_row=0,
                    max_col=0,
                    is_rtl=0,
                    is_protected=0,
                    editable=int(sheet.editable),
                    not_editable_reason=sheet.not_editable_reason,
                    features_json="{}",
                )
            )
        return wid

    def add_records(self, workspace_id: str, worksheet_id: str, records: Sequence[NewRecord]) -> None:
        if not records:
            return
        payload = []
        for r in records:
            values = dumps(list(r.values))
            payload.append(
                {
                    "uid": new_id(),
                    "worksheet_id": worksheet_id,
                    "origin_row": r.row,
                    "current_row": r.row,
                    "original_values": values,
                    "current_values": values,
                    "origin_row_hash": r.row_hash,
                    "search_text": r.search_text,
                }
            )
        with self._db(workspace_id).write() as s:
            s.execute(insert(RecordRow), payload)

    def finish_worksheet(
        self,
        workspace_id: str,
        worksheet_id: str,
        sheet: SheetInfo,
        header_row: int | None,
        data_first_row: int | None,
        data_last_row: int | None,
        columns: Sequence[ColumnStats],
    ) -> None:
        with self._db(workspace_id).write() as s:
            row = s.get(WorksheetRow, worksheet_id)
            if row is None:
                raise NotFoundError("worksheet not found", {"worksheetId": worksheet_id})
            row.dimension_ref = sheet.dimension
            row.max_row = sheet.max_row
            row.max_col = sheet.max_col
            row.header_row = header_row
            row.data_first_row = data_first_row
            row.data_last_row = data_last_row
            row.is_rtl = int(sheet.is_rtl)
            row.is_protected = int(sheet.is_protected)
            row.editable = int(sheet.editable)
            row.not_editable_reason = sheet.not_editable_reason
            row.features_json = dumps(sheet.features)
            row.record_count = s.execute(
                select(func.count()).select_from(RecordRow).where(RecordRow.worksheet_id == worksheet_id)
            ).scalar_one()
            for c in columns:
                s.add(
                    WorksheetColumnRow(
                        id=new_id(),
                        worksheet_id=worksheet_id,
                        col_index=c.col_index,
                        col_letter=column_letter(c.col_index),
                        header_text=c.header,
                        header_normalized=" ".join(c.header.split()).casefold() if c.header else None,
                        inferred_type=c.inferred_type,
                        stats_json=dumps({"nonEmpty": c.non_empty}),
                        is_hidden=int(c.hidden),
                    )
                )

    def complete_import(self, workspace_id: str, file_id: str, done: ImportCompletion) -> SourceFile:
        insp = done.inspection
        with self._db(workspace_id).write() as s:
            row = self._source(s, file_id)
            now = utc_now_iso()
            wc = s.get(WorkingCopyRow, file_id)
            if wc is None:
                s.add(
                    WorkbookVersionRow(
                        id=done.version_id,
                        source_file_id=file_id,
                        version_no=1,
                        kind="initial_copy",
                        relpath=done.version_relpath,
                        sha256=done.version_sha256,
                        size_bytes=done.version_size,
                        verification_status="not_applicable",
                        created_at=now,
                    )
                )
                s.flush()
                s.add(
                    WorkingCopyRow(
                        source_file_id=file_id,
                        current_version_id=done.version_id,
                        base_version_id=done.version_id,
                        updated_at=now,
                    )
                )
                s.add(
                    WorkbookManifestRow(
                        id=new_id(),
                        version_id=done.version_id,
                        relpath=done.manifest_relpath,
                        sha256=done.manifest_sha256,
                        generator_version=str(insp.manifest.get("generator", "")),
                        summary_json=dumps(insp.summary),
                    )
                )
            previous = json.loads(row.risk_summary_json) if row.risk_summary_json else {}
            row.status = FileStatus.ANALYZED.value
            row.compatibility = insp.compatibility.value
            row.risk_summary_json = dumps(
                {
                    **insp.summary,
                    "options": previous.get("options", {}),
                    "flagDetails": [
                        {
                            "code": f.code,
                            "level": f.level.value,
                            "reasonKey": f.reason_key,
                            "sheet": f.sheet,
                            "params": f.params,
                        }
                        for f in insp.flags
                    ],
                }
            )
            row.csv_dialect_json = dumps(insp.csv_dialect) if insp.csv_dialect else None
            row.error_json = None
            append_audit(
                s,
                AuditEvent(
                    event_type="file.analyzed",
                    source_file_id=file_id,
                    detail={"sheets": len(insp.sheets), "compatibility": insp.compatibility.value},
                ),
            )
            _bump(s)
            return self._file(s, row)

    def fail_import(self, workspace_id: str, file_id: str, error: dict[str, Any]) -> None:
        with self._db(workspace_id).write() as s:
            row = self._source(s, file_id)
            used = s.execute(
                select(func.count())
                .select_from(OperationItemRow)
                .where(OperationItemRow.source_file_id == file_id)
            ).scalar_one()
            if not used:
                self._clear_extraction(s, file_id)
            row.status = FileStatus.FAILED.value
            row.error_json = dumps(error)
            append_audit(
                s,
                AuditEvent(
                    event_type="file.analysis_failed",
                    source_file_id=file_id,
                    result=AuditResult.FAILURE,
                    detail={"code": str(error.get("code", ""))},
                ),
            )
            _bump(s)

    # ================================================================== reads
    def worksheets(self, workspace_id: str, file_id: str) -> list[Worksheet]:
        with self._db(workspace_id).read() as s:
            self._source(s, file_id)
            rows = s.execute(
                select(WorksheetRow)
                .where(WorksheetRow.source_file_id == file_id)
                .order_by(WorksheetRow.sheet_index)
            ).scalars()
            return [self._worksheet(r) for r in rows]

    def worksheet(self, workspace_id: str, worksheet_id: str) -> Worksheet:
        with self._db(workspace_id).read() as s:
            row = s.get(WorksheetRow, worksheet_id)
            if row is None:
                raise NotFoundError("worksheet not found", {"worksheetId": worksheet_id})
            return self._worksheet(row)

    def columns(self, workspace_id: str, worksheet_id: str) -> list[WorksheetColumn]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(WorksheetColumnRow)
                .where(WorksheetColumnRow.worksheet_id == worksheet_id)
                .order_by(WorksheetColumnRow.col_index)
            ).scalars()
            return [
                WorksheetColumn(
                    col_index=r.col_index,
                    letter=r.col_letter,
                    header=r.header_text,
                    inferred_type=r.inferred_type,
                    is_hidden=bool(r.is_hidden),
                    non_empty=int(json.loads(r.stats_json or "{}").get("nonEmpty", 0)),
                )
                for r in rows
            ]

    @staticmethod
    def _record(r: RecordRow) -> RecordView:
        return RecordView(
            uid=r.uid,
            worksheet_id=r.worksheet_id,
            row=r.origin_row,
            original=_cells(r.original_values),
            current=_cells(r.current_values),
        )

    def rows(self, workspace_id: str, worksheet_id: str, start_row: int, limit: int) -> list[RecordView]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(RecordRow)
                .where(RecordRow.worksheet_id == worksheet_id, RecordRow.origin_row >= max(start_row, 1))
                .order_by(RecordRow.origin_row)
                .limit(limit)
            ).scalars()
            return [self._record(r) for r in rows]

    def records(self, workspace_id: str, uids: Sequence[str]) -> list[RecordView]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(select(RecordRow).where(RecordRow.uid.in_(list(uids)))).scalars()
            return [self._record(r) for r in rows]

    def manifest_info(self, workspace_id: str, file_id: str) -> tuple[VersionInfo, str, dict[str, Any]]:
        with self._db(workspace_id).read() as s:
            self._source(s, file_id)
            wc = s.get(WorkingCopyRow, file_id)
            if wc is None:
                raise NotFoundError("file has no analysed version yet", {"fileId": file_id})
            v = s.get(WorkbookVersionRow, wc.current_version_id)
            m = s.execute(
                select(WorkbookManifestRow).where(WorkbookManifestRow.version_id == wc.current_version_id)
            ).scalar_one()
            assert v is not None
            return (
                VersionInfo(id=v.id, version_no=v.version_no, sha256=v.sha256, kind=v.kind),
                m.relpath,
                json.loads(m.summary_json),
            )

    # ================================================================== operations
    def record_operation(self, workspace_id: str, op: NewOperation, expected_revision: int) -> Operation:
        """Applies an operation immediately (no approval step needed)."""
        with self._db(workspace_id).write() as s:
            _check_revision(s, expected_revision)
            ws = s.execute(select(WorkspaceRow)).scalar_one()
            now = utc_now_iso()
            ws.ops_seq += 1
            row = OperationRow(
                id=new_id(),
                seq=ws.ops_seq,
                op_type=op.op_type,
                status="applied",
                destructive=int(op.destructive),
                approval="approved" if op.acknowledged else "not_required",
                approved_by="local-user" if op.acknowledged else None,
                approved_at=now if op.acknowledged else None,
                reason=op.reason,
                source_context_json=_op_context(op),
                created_at=now,
                applied_at=now,
            )
            s.add(row)
            s.flush()
            self._apply(s, row, op, now)
            revision = _bump(s)
            return _operation(row, op.items[0].file_id if op.items else None, len(op.items), revision)

    def _apply(self, s: Session, row: OperationRow, op: NewOperation, now: str) -> None:
        """Writes the cells of ``op`` (old values re-checked) and links what it resolves."""
        ws = s.execute(select(WorkspaceRow)).scalar_one()
        user_action = op.op_type != "compensation"
        row.history_state = "done" if user_action else None
        if user_action:  # a new edit ends the redo stack (ADR-037 undo/redo)
            s.execute(
                update(OperationRow)
                .where(OperationRow.history_state == "undone", OperationRow.id != row.id)
                .values(history_state="dropped")
            )
        records = {
            r.uid: r
            for r in s.execute(
                select(RecordRow).where(RecordRow.uid.in_([i.record_uid for i in op.items]))
            ).scalars()
        }
        approval = row.approval
        item_rows: list[dict[str, Any]] = []
        audits: list[AuditEvent] = []
        for seq, item in enumerate(op.items, start=1):
            rec = records.get(item.record_uid)
            if rec is None:
                raise NotFoundError("record not found", {"recordUid": item.record_uid})
            current = json.loads(rec.current_values)
            while len(current) < item.col:
                current.append(None)
            stored = current[item.col - 1]
            old_now = cell_from_dict(stored) if stored is not None else None
            if not _same(old_now, item.old):  # changed after the client read it
                raise ConcurrencyConflictError(ws.revision)
            new_dict = cell_to_dict(item.new)
            if item.new.t == "z" and item.new.style is None:
                new_dict = cell_to_dict(CellValue("z", style=old_now.style if old_now else None))
            elif old_now is not None and old_now.style is not None and "s" not in new_dict:
                new_dict["s"] = old_now.style
            current[item.col - 1] = new_dict
            while current and current[-1] is None:
                current.pop()
            rec.current_values = dumps(current)
            rec.search_text = search_text(cell_from_dict(c) if c else None for c in current)
            ref = cell_ref(item.row, item.col)
            item_rows.append(
                {
                    "id": new_id(),
                    "operation_id": row.id,
                    "item_seq": seq,
                    "kind": "cell_set",
                    "source_file_id": item.file_id,
                    "worksheet_id": item.worksheet_id,
                    "record_uid": item.record_uid,
                    "col_index": item.col,
                    "location_json": dumps(
                        {"sheet": item.sheet_name, "row": item.row, "col": item.col, "ref": ref}
                    ),
                    "old_value": dumps(cell_to_dict(item.old) if item.old else {"t": "z"}),
                    "new_value": dumps(new_dict),
                    "status": "applied",
                }
            )
            audits.append(
                AuditEvent(
                    event_type="operation.applied",
                    operation_id=row.id,
                    source_file_id=item.file_id,
                    worksheet_name=item.sheet_name,
                    location=ref,
                    old_value=_audit_text(item.old),
                    new_value=_audit_text(item.new),
                    reason=op.reason,
                    approval_status=approval,
                    detail={"opType": op.op_type} if op.op_type != "cell_set" else None,
                )
            )
        s.flush()  # record updates
        if item_rows:
            s.execute(insert(OperationItemRow), item_rows)
        append_audit_many(s, audits, at=now)
        if op.proposal_ids:
            link_proposals(s, row.id, op.proposal_ids, now)
        if op.issue_ids:
            resolve_issues(s, row.id, op.issue_ids)
        if op.group_id is not None:
            link_merge(s, row.id, op.group_id, op.primary_record_uid, now)
        if op.reconciliation_item_ids:
            link_items(s, row.id, op.reconciliation_item_ids, now)

    def preview_operation(
        self, workspace_id: str, op: NewOperation, token_hash: str, expected_revision: int
    ) -> Operation:
        """Stores a planned operation awaiting approval. Nothing is written to records or
        operation_items until it is approved, so save/undo never see it; the revision stays."""
        with self._db(workspace_id).write() as s:
            _check_revision(s, expected_revision)
            ws = s.execute(select(WorkspaceRow)).scalar_one()
            self._check_old_values(s, op, ws.revision)
            now = utc_now_iso()
            ws.ops_seq += 1
            file_id = op.items[0].file_id if op.items else None
            row = OperationRow(
                id=new_id(),
                seq=ws.ops_seq,
                op_type=op.op_type,
                status="previewed",
                destructive=int(op.destructive),
                approval="pending",
                confirmation_token_hash=token_hash,
                reason=op.reason,
                source_context_json=dumps(
                    {
                        **json.loads(_op_context(op) or "{}"),
                        "revision": expected_revision,
                        "fileId": file_id,
                        "plan": [_plan_item(i) for i in op.items],
                    }
                ),
                created_at=now,
            )
            s.add(row)
            append_audit(
                s,
                AuditEvent(
                    event_type="operation.previewed",
                    operation_id=row.id,
                    source_file_id=file_id,
                    reason=op.reason,
                    approval_status="pending",
                    detail={"opType": op.op_type, "cells": len(op.items), "destructive": op.destructive},
                ),
            )
            return _operation(row, file_id, len(op.items), ws.revision)

    @staticmethod
    def _check_old_values(s: Session, op: NewOperation, revision: int) -> None:
        records = {
            r.uid: r
            for r in s.execute(
                select(RecordRow).where(RecordRow.uid.in_([i.record_uid for i in op.items]))
            ).scalars()
        }
        for item in op.items:
            rec = records.get(item.record_uid)
            if rec is None:
                raise NotFoundError("record not found", {"recordUid": item.record_uid})
            current = json.loads(rec.current_values)
            stored = current[item.col - 1] if item.col <= len(current) else None
            if not _same(cell_from_dict(stored) if stored is not None else None, item.old):
                raise ConcurrencyConflictError(revision)

    def approve_operation(self, workspace_id: str, operation_id: str, token_hash: str) -> Operation:
        with self._db(workspace_id).write() as s:
            row = self._pending_operation(s, operation_id)
            ctx = json.loads(row.source_context_json or "{}")
            revision = s.execute(select(WorkspaceRow.revision)).scalar_one()
            if not hmac.compare_digest(row.confirmation_token_hash or "", token_hash):
                raise ConfirmationMismatchError(
                    "confirmation token does not match this preview", {"operationId": operation_id}
                )
            if revision != ctx.get("revision"):  # anything changed since the preview
                raise ConfirmationMismatchError(
                    "data changed after the preview; preview again",
                    {"operationId": operation_id, "reason": "revision_changed"},
                )
            items = tuple(_unplan_item(d) for d in ctx.get("plan", []))
            op = NewOperation(
                op_type=row.op_type,
                reason=row.reason,
                items=items,
                destructive=bool(row.destructive),
                group_id=ctx.get("groupId"),
                primary_record_uid=ctx.get("primaryRecordUid"),
                reconciliation_item_ids=tuple(ctx.get("reconciliationItemIds", [])),
            )
            now = utc_now_iso()
            row.status = "applied"
            row.approval = "approved"
            row.approved_by = "local-user"
            row.approved_at = now
            row.applied_at = now
            row.confirmation_token_hash = None  # single use
            ctx.pop("plan", None)
            row.source_context_json = dumps(ctx)
            self._apply(s, row, op, now)
            revision = _bump(s)
            return _operation(row, ctx.get("fileId"), len(items), revision)

    def reject_operation(self, workspace_id: str, operation_id: str, reason: str | None) -> Operation:
        with self._db(workspace_id).write() as s:
            row = self._pending_operation(s, operation_id)
            ctx = json.loads(row.source_context_json or "{}")
            row.status = "rejected"
            row.approval = "rejected"
            row.confirmation_token_hash = None
            append_audit(
                s,
                AuditEvent(
                    event_type="operation.rejected",
                    operation_id=row.id,
                    source_file_id=ctx.get("fileId"),
                    reason=reason,
                    approval_status="rejected",
                    detail={"opType": row.op_type},
                ),
            )
            revision = s.execute(select(WorkspaceRow.revision)).scalar_one()
            return _operation(row, ctx.get("fileId"), len(ctx.get("plan", [])), revision)

    @staticmethod
    def _pending_operation(s: Session, operation_id: str) -> OperationRow:
        row = s.get(OperationRow, operation_id)
        if row is None:
            raise NotFoundError("operation not found", {"operationId": operation_id})
        if row.status != "previewed":
            raise ValidationFailedError(
                "operation is not waiting for approval",
                {"field": "operationId", "reason": "not_previewed", "status": row.status},
            )
        return row

    def operation_preview_items(self, workspace_id: str, operation_id: str) -> list[NewOperationItem]:
        with self._db(workspace_id).read() as s:
            row = s.get(OperationRow, operation_id)
            if row is None:
                raise NotFoundError("operation not found", {"operationId": operation_id})
            ctx = json.loads(row.source_context_json or "{}")
            return [_unplan_item(d) for d in ctx.get("plan", [])]

    def list_operations(self, workspace_id: str, flt: OperationFilter, page: PageRequest) -> Page[Operation]:
        with self._db(workspace_id).read() as s:
            files = (
                select(
                    OperationItemRow.operation_id.label("op_id"),
                    func.min(OperationItemRow.source_file_id).label("file_id"),
                    func.count().label("n"),
                )
                .group_by(OperationItemRow.operation_id)
                .subquery()
            )
            q = select(OperationRow, files.c.file_id, files.c.n).outerjoin(
                files, files.c.op_id == OperationRow.id
            )
            if flt.status:
                q = q.where(OperationRow.status == flt.status)
            if flt.op_type:
                q = q.where(OperationRow.op_type == flt.op_type)
            if flt.file_id:
                q = q.where(
                    (files.c.file_id == flt.file_id)
                    | (func.json_extract(OperationRow.source_context_json, "$.fileId") == flt.file_id)
                )
            if page.cursor:
                q = q.where(OperationRow.seq < int(page.cursor))
            rows = s.execute(q.order_by(OperationRow.seq.desc()).limit(page.limit + 1)).all()
            revision = s.execute(select(WorkspaceRow.revision)).scalar_one()
            items: list[Operation] = []
            for row, file_id, n in rows[: page.limit]:
                ctx = json.loads(row.source_context_json or "{}")
                count = int(n) if n else len(ctx.get("plan", []))
                items.append(_operation(row, file_id or ctx.get("fileId"), count, revision))
            more = len(rows) > page.limit
            return Page(items=items, next_cursor=str(items[-1].seq) if more and items else None)

    def get_operation(self, workspace_id: str, operation_id: str) -> Operation:
        with self._db(workspace_id).read() as s:
            row = s.get(OperationRow, operation_id)
            if row is None:
                raise NotFoundError("operation not found", {"operationId": operation_id})
            items = (
                s.execute(
                    select(OperationItemRow.source_file_id).where(
                        OperationItemRow.operation_id == operation_id
                    )
                )
                .scalars()
                .all()
            )
            revision = s.execute(select(WorkspaceRow.revision)).scalar_one()
            ctx = json.loads(row.source_context_json or "{}")
            return _operation(
                row,
                items[0] if items else ctx.get("fileId"),
                len(items) or len(ctx.get("plan", [])),
                revision,
            )

    def pending_items(self, workspace_id: str, file_id: str) -> list[PendingItem]:
        with self._db(workspace_id).read() as s:
            q = (
                select(OperationItemRow, OperationRow.seq, WorksheetRow.sheet_index, RecordRow.origin_row)
                .join(OperationRow, OperationRow.id == OperationItemRow.operation_id)
                .join(WorksheetRow, WorksheetRow.id == OperationItemRow.worksheet_id)
                .join(RecordRow, RecordRow.uid == OperationItemRow.record_uid)
                .where(
                    OperationItemRow.source_file_id == file_id,
                    OperationItemRow.status == "applied",
                    OperationRow.status == "applied",
                )
                .order_by(OperationRow.seq, OperationItemRow.item_seq)
            )
            out: list[PendingItem] = []
            for item, _seq, sheet_index, row_no in s.execute(q):
                out.append(
                    PendingItem(
                        id=item.id,
                        operation_id=item.operation_id,
                        worksheet_id=item.worksheet_id,
                        sheet_index=sheet_index,
                        record_uid=item.record_uid,
                        row=row_no,
                        col=item.col_index,
                        new=cell_from_dict(json.loads(item.new_value)),
                    )
                )
            return out

    # ================================================================== save (ADR-037)
    def save_context(self, workspace_id: str, file_id: str) -> SaveContext:
        with self._db(workspace_id).read() as s:
            row = self._source(s, file_id)
            wc = s.get(WorkingCopyRow, file_id)
            if wc is None:
                raise FileNotEditableError(
                    "file has no analysed version", {"fileId": file_id, "reason": "not_analyzed"}
                )
            v = s.get(WorkbookVersionRow, wc.current_version_id)
            m = s.execute(
                select(WorkbookManifestRow).where(WorkbookManifestRow.version_id == wc.current_version_id)
            ).scalar_one()
            assert v is not None
            return SaveContext(
                file=self._file(s, row),
                base_version_id=v.id,
                base_version_no=v.version_no,
                base_relpath=v.relpath,
                summary=json.loads(m.summary_json),
                csv_dialect=json.loads(row.csv_dialect_json) if row.csv_dialect_json else None,
                vault_relpath=row.vault_relpath,
            )

    def get_save(self, workspace_id: str, save_id: str) -> dict[str, Any]:
        with self._db(workspace_id).read() as s:
            row = s.get(SaveJournalRow, save_id)
            if row is None:
                raise NotFoundError("save not found", {"saveId": save_id})
            verification = None
            version_no = None
            if row.new_version_id:
                v = s.get(WorkbookVersionRow, row.new_version_id)
                if v is not None:
                    version_no = v.version_no
                    if v.verification_report_json:
                        verification = json.loads(v.verification_report_json)
            return {
                "id": row.id,
                "fileId": row.source_file_id,
                "state": row.state,
                "baseVersionId": row.base_version_id,
                "newVersionId": row.new_version_id,
                "newVersionNo": version_no,
                "error": json.loads(row.error_json) if row.error_json else None,
                "verification": verification,
                "createdAt": row.created_at,
                "updatedAt": row.updated_at,
            }

    def begin_save(
        self, workspace_id: str, file_id: str, save_id: str, base_version_id: str, staged: str
    ) -> None:
        now = utc_now_iso()
        with self._db(workspace_id).write() as s:
            active = s.execute(
                select(func.count())
                .select_from(SaveJournalRow)
                .where(
                    SaveJournalRow.source_file_id == file_id,
                    SaveJournalRow.state.in_(("writing", "verified")),
                )
            ).scalar_one()
            if active:
                raise SaveInProgressError("a save of this file is already running", {"fileId": file_id})
            s.add(
                SaveJournalRow(
                    id=save_id,
                    source_file_id=file_id,
                    kind="save",
                    state="writing",
                    base_version_id=base_version_id,
                    staged_relpath=staged,
                    created_at=now,
                    updated_at=now,
                )
            )

    def mark_save_verified(self, workspace_id: str, save_id: str, target: str, sha256: str) -> None:
        with self._db(workspace_id).write() as s:
            row = s.get(SaveJournalRow, save_id)
            if row is None or row.state != "writing":
                raise ValidationFailedError("save journal not in writing state", {"saveId": save_id})
            row.state = "verified"
            row.target_relpath = target
            row.expected_sha256 = sha256
            row.updated_at = utc_now_iso()

    def commit_save(self, workspace_id: str, commit: SaveCommit) -> VersionInfo:
        with self._db(workspace_id).write() as s:
            journal = s.get(SaveJournalRow, commit.save_id)
            if journal is None or journal.state != "verified":
                raise ValidationFailedError("save journal not verified", {"saveId": commit.save_id})
            wc = s.get(WorkingCopyRow, commit.file_id)
            if wc is None or wc.current_version_id != journal.base_version_id:
                raise ConcurrencyConflictError(s.execute(select(WorkspaceRow.revision)).scalar_one())
            now = utc_now_iso()
            s.add(
                WorkbookVersionRow(
                    id=commit.new_version_id,
                    source_file_id=commit.file_id,
                    version_no=commit.new_version_no,
                    parent_version_id=journal.base_version_id,
                    kind="committed",
                    relpath=commit.relpath,
                    sha256=commit.sha256,
                    size_bytes=commit.size,
                    verification_status="passed",
                    verification_report_json=dumps(commit.verification),
                    save_id=commit.save_id,
                    created_at=now,
                )
            )
            s.flush()
            s.add(
                WorkbookManifestRow(
                    id=new_id(),
                    version_id=commit.new_version_id,
                    relpath=commit.manifest_relpath,
                    sha256=commit.manifest_sha256,
                    generator_version=str(commit.inspection.manifest.get("generator", "")),
                    summary_json=dumps(commit.inspection.summary),
                )
            )
            wc.current_version_id = commit.new_version_id
            wc.updated_at = now
            written = rowcount(
                s.execute(
                    update(OperationItemRow)
                    .where(OperationItemRow.id.in_(commit.item_ids), OperationItemRow.status == "applied")
                    .values(status="committed")
                )
            )
            if written != len(commit.item_ids):
                # An edit in this save was undone meanwhile: the file would not match the records.
                raise ConcurrencyConflictError(s.execute(select(WorkspaceRow.revision)).scalar_one())
            for op_id in commit.operation_ids:
                remaining = s.execute(
                    select(func.count())
                    .select_from(OperationItemRow)
                    .where(OperationItemRow.operation_id == op_id, OperationItemRow.status == "applied")
                ).scalar_one()
                values: dict[str, Any] = {"save_id": commit.save_id}
                if not remaining:
                    values |= {"status": "committed", "committed_at": now}
                s.execute(update(OperationRow).where(OperationRow.id == op_id).values(**values))
            # keep per-sheet facts in sync with the new version (formula counts, calcChain, …)
            for sheet in commit.inspection.sheets:
                s.execute(
                    update(WorksheetRow)
                    .where(
                        WorksheetRow.source_file_id == commit.file_id, WorksheetRow.sheet_index == sheet.index
                    )
                    .values(features_json=dumps(sheet.features), dimension_ref=sheet.dimension)
                )
            src = self._source(s, commit.file_id)
            previous = json.loads(src.risk_summary_json) if src.risk_summary_json else {}
            src.risk_summary_json = dumps(
                {
                    **commit.inspection.summary,
                    "options": previous.get("options", {}),
                    "flagDetails": previous.get("flagDetails", []),
                }
            )
            src.compatibility = commit.inspection.compatibility.value
            journal.state = "committed"
            journal.new_version_id = commit.new_version_id
            journal.updated_at = now
            append_audit(
                s,
                AuditEvent(
                    event_type="file.saved",
                    source_file_id=commit.file_id,
                    detail={
                        "versionNo": commit.new_version_no,
                        "cells": len(commit.item_ids),
                        "saveId": commit.save_id,
                    },
                ),
            )
            _bump(s)
            return VersionInfo(
                id=commit.new_version_id,
                version_no=commit.new_version_no,
                sha256=commit.sha256,
                kind="committed",
            )

    def abort_save(self, workspace_id: str, save_id: str, error: dict[str, Any]) -> None:
        with self._db(workspace_id).write() as s:
            row = s.get(SaveJournalRow, save_id)
            if row is None or row.state in ("committed", "aborted"):
                return
            row.state = "aborted"
            row.error_json = dumps(error)
            row.updated_at = utc_now_iso()
            append_audit(
                s,
                AuditEvent(
                    event_type="file.save_failed",
                    source_file_id=row.source_file_id,
                    result=AuditResult.FAILURE,
                    detail={"saveId": save_id, "code": str(error.get("code", ""))},
                ),
            )

    def record_rejection(self, workspace_id: str, filename: str, error: dict[str, Any]) -> None:
        with self._db(workspace_id).write() as s:
            append_audit(
                s,
                AuditEvent(
                    event_type="file.rejected",
                    result=AuditResult.FAILURE,
                    new_value=filename,
                    detail={
                        "code": str(error.get("code", "")),
                        "reason": str(error.get("params", {}).get("reason", "")),
                    },
                ),
            )

    def purge_version(self, workspace_id: str, version_id: str) -> str | None:
        with self._db(workspace_id).write() as s:
            v = s.get(WorkbookVersionRow, version_id)
            if v is None or v.purged_at is not None:
                return None
            current = s.execute(
                select(func.count())
                .select_from(WorkingCopyRow)
                .where(WorkingCopyRow.current_version_id == version_id)
            ).scalar_one()
            if current:
                return None
            v.purged_at = utc_now_iso()
            return v.relpath


def _same(a: CellValue | None, b: CellValue | None) -> bool:
    a_empty = a is None or a.is_empty
    b_empty = b is None or b.is_empty
    if a_empty or b_empty:
        return a_empty and b_empty
    assert a is not None and b is not None
    return a.same_content(b)


def _operation(row: OperationRow, file_id: str | None, count: int, revision: int) -> Operation:
    return Operation(
        id=row.id,
        seq=row.seq,
        op_type=row.op_type,
        status=row.status,
        approval=row.approval,
        reason=row.reason,
        file_id=file_id,
        item_count=count,
        created_at=row.created_at,
        revision=revision,
        save_id=row.save_id,
        destructive=bool(row.destructive),
        applied_at=row.applied_at,
    )


def _op_context(op: NewOperation) -> str | None:
    ctx: dict[str, Any] = dict(op.context or {})
    if op.acknowledged:
        ctx["acknowledged"] = [f.code for f in op.acknowledged]
    if op.group_id is not None:
        ctx["groupId"] = op.group_id
    if op.primary_record_uid is not None:
        ctx["primaryRecordUid"] = op.primary_record_uid
    if op.reconciliation_item_ids:
        ctx["reconciliationItemIds"] = list(op.reconciliation_item_ids)
    return dumps(ctx) if ctx else None


def _plan_item(i: NewOperationItem) -> dict[str, Any]:
    return {
        "fileId": i.file_id,
        "worksheetId": i.worksheet_id,
        "sheet": i.sheet_name,
        "recordUid": i.record_uid,
        "row": i.row,
        "col": i.col,
        "old": cell_to_dict(i.old) if i.old is not None else None,
        "new": cell_to_dict(i.new),
    }


def _unplan_item(d: dict[str, Any]) -> NewOperationItem:
    return NewOperationItem(
        file_id=d["fileId"],
        worksheet_id=d["worksheetId"],
        sheet_name=d["sheet"],
        record_uid=d["recordUid"],
        row=d["row"],
        col=d["col"],
        old=cell_from_dict(d["old"]) if d["old"] is not None else None,
        new=cell_from_dict(d["new"]),
    )


def _audit_text(value: CellValue | None) -> str | None:
    if value is None or value.is_empty:
        return None
    if value.t == "f":
        return "=" + (value.formula or "")
    return value.raw
