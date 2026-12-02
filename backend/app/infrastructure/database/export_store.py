"""Export jobs in workspace.db (DATABASE.md §4.7). State changes and their audit events share one
transaction (ADR-022)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.entities.audit import AuditEvent, AuditResult
from app.domain.entities.export import (
    ExportArtifact,
    ExportFormat,
    ExportJob,
    ExportSource,
    ExportStatus,
    ExportTarget,
    ExportType,
)
from app.domain.errors import FileNotEditableError, NotFoundError
from app.infrastructure.clock_ids import utc_now_iso
from app.infrastructure.database.audit_store import append_audit
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.file_store import dumps
from app.infrastructure.database.models.exports import ExportJobRow
from app.infrastructure.database.models.files import (
    SourceFileRow,
    WorkbookManifestRow,
    WorkbookVersionRow,
    WorkingCopyRow,
)


def _entity(row: ExportJobRow) -> ExportJob:
    return ExportJob(
        id=row.id,
        file_id=row.source_file_id,
        export_type=ExportType(row.export_type),
        format=ExportFormat(row.format),
        source_version_id=row.source_version_id,
        source_version_no=row.source_version_no,
        target=ExportTarget(row.target),
        file_name=row.file_name,
        status=ExportStatus(row.status),
        created_at=row.created_at,
        target_path=row.target_path,
        stored_relpath=row.stored_relpath,
        temp_relpath=row.temp_relpath,
        verification=json.loads(row.verification_report_json) if row.verification_report_json else None,
        error=json.loads(row.error_json) if row.error_json else None,
        sha256=row.sha256,
        size_bytes=row.size_bytes,
        job_id=row.job_id,
        finished_at=row.finished_at,
        purged_at=row.purged_at,
        overwritten=bool(row.overwritten),
    )


class SqliteExportRepository:
    def __init__(self, db_for: Callable[[str], SqliteDatabase]) -> None:
        self._db = db_for

    @staticmethod
    def _row(s: Session, export_id: str) -> ExportJobRow:
        row = s.get(ExportJobRow, export_id)
        if row is None:
            raise NotFoundError("export not found", {"exportId": export_id})
        return row

    def source(self, workspace_id: str, file_id: str) -> ExportSource:
        with self._db(workspace_id).read() as s:
            f = s.get(SourceFileRow, file_id)
            if f is None or f.removed_at is not None:
                raise NotFoundError("file not found", {"fileId": file_id})
            wc = s.get(WorkingCopyRow, file_id)
            v = s.get(WorkbookVersionRow, wc.current_version_id) if wc is not None else None
            if v is None:
                raise FileNotEditableError(
                    "file has no analysed version", {"fileId": file_id, "reason": "not_analyzed"}
                )
            manifest = s.execute(
                select(WorkbookManifestRow.relpath).where(WorkbookManifestRow.version_id == v.id)
            ).scalar_one_or_none()
            return ExportSource(
                file_id=file_id,
                display_name=f.display_name,
                format=f.format,
                version_id=v.id,
                version_no=v.version_no,
                relpath=v.relpath,
                sha256=v.sha256,
                manifest_relpath=manifest,
            )

    def create(self, workspace_id: str, job: ExportJob, params: dict[str, Any]) -> ExportJob:
        with self._db(workspace_id).write() as s:
            row = ExportJobRow(
                id=job.id,
                source_file_id=job.file_id,
                export_type=job.export_type.value,
                format=job.format.value,
                source_version_id=job.source_version_id,
                source_version_no=job.source_version_no,
                params_json=dumps(params),
                target=job.target.value,
                file_name=job.file_name,
                target_path=job.target_path,
                status=job.status.value,
                created_at=job.created_at,
            )
            s.add(row)
            s.flush()
            return _entity(row)

    def get(self, workspace_id: str, export_id: str) -> ExportJob:
        with self._db(workspace_id).read() as s:
            return _entity(self._row(s, export_id))

    def list_jobs(self, workspace_id: str, file_id: str | None, limit: int) -> list[ExportJob]:
        with self._db(workspace_id).read() as s:
            q = select(ExportJobRow).order_by(ExportJobRow.created_at.desc(), ExportJobRow.id.desc())
            if file_id is not None:
                q = q.where(ExportJobRow.source_file_id == file_id)
            return [_entity(r) for r in s.execute(q.limit(limit)).scalars()]

    def set_status(
        self, workspace_id: str, export_id: str, status: ExportStatus, *, temp_relpath: str | None = None
    ) -> None:
        with self._db(workspace_id).write() as s:
            row = self._row(s, export_id)
            row.status = status.value
            if temp_relpath is not None:
                row.temp_relpath = temp_relpath

    def set_job(self, workspace_id: str, export_id: str, job_id: str) -> None:
        with self._db(workspace_id).write() as s:
            self._row(s, export_id).job_id = job_id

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
        with self._db(workspace_id).write() as s:
            row = self._row(s, export_id)
            row.status = ExportStatus.COMPLETED.value
            row.sha256 = artifact.sha256
            row.size_bytes = artifact.size
            row.verification_report_json = dumps(artifact.verification)
            row.stored_relpath = stored_relpath
            row.target_path = target_path
            row.temp_relpath = None
            row.overwritten = overwritten
            row.finished_at = utc_now_iso()
            append_audit(
                s,
                AuditEvent(
                    event_type="export.completed",
                    source_file_id=row.source_file_id,
                    reason="overwrite_confirmed" if overwritten else None,
                    detail={
                        "exportId": row.id,
                        "exportType": row.export_type,
                        "format": row.format,
                        "target": row.target,
                        "fileName": row.file_name,
                        "versionNo": row.source_version_no,
                        "sha256": artifact.sha256,
                        "overwritten": overwritten,
                    },
                ),
            )
            s.flush()
            return _entity(row)

    def fail(self, workspace_id: str, export_id: str, error: dict[str, Any]) -> None:
        with self._db(workspace_id).write() as s:
            row = self._row(s, export_id)
            row.status = ExportStatus.FAILED.value
            row.error_json = dumps(error)
            row.temp_relpath = None
            row.finished_at = utc_now_iso()
            append_audit(
                s,
                AuditEvent(
                    event_type="export.failed",
                    source_file_id=row.source_file_id,
                    result=AuditResult.FAILURE,
                    detail={
                        "exportId": row.id,
                        "format": row.format,
                        "target": row.target,
                        "fileName": row.file_name,
                        "code": str(error.get("code", "INTERNAL_ERROR")),
                    },
                ),
            )

    def stale_downloads(self, workspace_id: str, keep: int) -> list[tuple[str, str]]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(ExportJobRow.id, ExportJobRow.stored_relpath)
                .where(
                    ExportJobRow.status == ExportStatus.COMPLETED.value,
                    ExportJobRow.stored_relpath.is_not(None),
                    ExportJobRow.purged_at.is_(None),
                )
                .order_by(ExportJobRow.finished_at.desc(), ExportJobRow.id.desc())
                .offset(keep)
            ).all()
        return [(r.id, r.stored_relpath) for r in rows if r.stored_relpath]

    def mark_purged(self, workspace_id: str, export_id: str) -> None:
        with self._db(workspace_id).write() as s:
            self._row(s, export_id).purged_at = utc_now_iso()


def recover_exports(s: Session) -> tuple[list[str], set[str]]:
    """Recovery on open (inside its write transaction): exports cut short by a crash → ``failed``.

    Returns the temp paths to delete (absolute paths in an export folder, recorded before the copy
    started) and the set of live download copies under ``exports/`` that must be kept."""
    temps: list[str] = []
    for row in s.execute(
        select(ExportJobRow).where(ExportJobRow.status.in_(("queued", "running", "verifying")))
    ).scalars():
        if row.temp_relpath:
            temps.append(row.temp_relpath)
        row.status = ExportStatus.FAILED.value
        row.error_json = dumps({"code": "EXPORT_INTERRUPTED", "messageKey": "errors.export.interrupted"})
        row.temp_relpath = None
        row.finished_at = utc_now_iso()
        append_audit(
            s,
            AuditEvent(
                event_type="export.failed",
                source_file_id=row.source_file_id,
                result=AuditResult.FAILURE,
                detail={"exportId": row.id, "code": "EXPORT_INTERRUPTED", "stage": "recovery"},
            ),
        )
    live = set(
        s.execute(
            select(ExportJobRow.stored_relpath).where(
                ExportJobRow.stored_relpath.is_not(None), ExportJobRow.purged_at.is_(None)
            )
        ).scalars()
    )
    return temps, {p for p in live if p}
