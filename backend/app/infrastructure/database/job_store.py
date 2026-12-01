"""Persistence of jobs in workspace.db (ADR-015)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select, update

from app.domain.entities.audit import AuditEvent, AuditResult
from app.domain.entities.job import ACTIVE_STATUSES, Job, JobStatus
from app.domain.errors import NotFoundError
from app.infrastructure.clock_ids import utc_now_iso
from app.infrastructure.database.audit_store import append_audit
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.models.workspace import JobRow


def _to_job(workspace_id: str, row: JobRow) -> Job:
    return Job(
        id=row.id,
        workspace_id=workspace_id,
        kind=row.kind,
        status=JobStatus(row.status),
        progress=row.progress,
        cancellable=bool(row.cancellable),
        stage_key=row.stage_key,
        result=None if row.result_json is None else json.loads(row.result_json),
        error=None if row.error_json is None else json.loads(row.error_json),
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


def insert(db: SqliteDatabase, workspace_id: str, job_id: str, kind: str, cancellable: bool) -> Job:
    with db.write() as s:
        row = JobRow(
            id=job_id,
            kind=kind,
            status=JobStatus.QUEUED.value,
            progress=0.0,
            cancellable=cancellable,
            created_at=utc_now_iso(),
        )
        s.add(row)
        s.flush()
        return _to_job(workspace_id, row)


def get(db: SqliteDatabase, workspace_id: str, job_id: str) -> Job:
    with db.read() as s:
        row = s.get(JobRow, job_id)
        if row is None:
            raise NotFoundError("job not found", {"jobId": job_id})
        return _to_job(workspace_id, row)


def set_fields(db: SqliteDatabase, job_id: str, **fields: Any) -> None:
    if "result" in fields:
        fields["result_json"] = json.dumps(fields.pop("result"), ensure_ascii=False)
    if "error" in fields:
        fields["error_json"] = json.dumps(fields.pop("error"), ensure_ascii=False)
    if "status" in fields and isinstance(fields["status"], JobStatus):
        fields["status"] = fields["status"].value
    with db.write() as s:
        s.execute(update(JobRow).where(JobRow.id == job_id).values(**fields))


def mark_orphans_interrupted(db: SqliteDatabase) -> tuple[str, ...]:
    """Recovery at open (ADR-015): jobs left active by a previous process become ``interrupted``."""
    now = utc_now_iso()
    active = [s.value for s in ACTIVE_STATUSES]
    with db.write() as s:
        ids = tuple(s.execute(select(JobRow.id).where(JobRow.status.in_(active))).scalars())
        if ids:
            append_audit(
                s,
                AuditEvent(
                    event_type="jobs.interrupted",
                    result=AuditResult.FAILURE,
                    reason="process ended while jobs were active",
                    detail={"count": len(ids)},
                ),
            )
            s.execute(
                update(JobRow)
                .where(JobRow.id.in_(ids))
                .values(
                    status=JobStatus.INTERRUPTED.value,
                    finished_at=now,
                    error_json=json.dumps(
                        {"code": "JOB_INTERRUPTED", "messageKey": "errors.job.interrupted"}
                    ),
                )
            )
    return ids
