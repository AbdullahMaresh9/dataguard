"""Background job runner (ADR-015).

* Bounded ``ThreadPoolExecutor``; job state is persisted in the owning workspace.db so a crash
  leaves a row that recovery marks ``interrupted`` on the next open.
* Cancellation is cooperative: the job polls ``ctx.cancel_requested`` (or calls
  ``ctx.raise_if_cancelled()``) and raises ``JobCancelledError``; nothing is killed mid-write.
* Errors are stored as Problem-like dicts (code + messageKey); no cell values are logged.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.domain.entities.job import Job, JobStatus
from app.domain.errors import DomainError, JobCancelledError, JobNotCancellableError, NotFoundError
from app.domain.interfaces.ports import JobFn
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database import job_store
from app.infrastructure.database.engine import SqliteDatabase

log = structlog.get_logger(__name__)

_PROGRESS_MIN_INTERVAL_S = 0.25


@dataclass(slots=True)
class _Context:
    db: SqliteDatabase
    job_id: str
    cancel_event: threading.Event = field(default_factory=threading.Event)
    _last_write: float = 0.0

    @property
    def cancel_requested(self) -> bool:
        return self.cancel_event.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise JobCancelledError

    def report(self, progress: float, stage_key: str | None = None) -> None:
        now = time.monotonic()
        progress = min(max(progress, 0.0), 1.0)
        if progress < 1.0 and now - self._last_write < _PROGRESS_MIN_INTERVAL_S:
            return
        self._last_write = now
        fields: dict[str, Any] = {"progress": progress, "heartbeat_at": utc_now_iso()}
        if stage_key is not None:
            fields["stage_key"] = stage_key
        job_store.set_fields(self.db, self.job_id, **fields)


def _problem(exc: BaseException) -> dict[str, Any]:
    if isinstance(exc, DomainError):
        return {"code": exc.code, "messageKey": exc.message_key, "params": exc.params}
    return {"code": "INTERNAL_ERROR", "messageKey": "errors.internal", "params": {}}


class ThreadJobRunner:
    def __init__(
        self,
        resolve_db: Callable[[str], SqliteDatabase],
        opened_workspaces: Callable[[], list[str]],
        *,
        max_workers: int = 2,
    ) -> None:
        self._resolve_db = resolve_db
        self._opened = opened_workspaces
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="dg-job")
        self._lock = threading.Lock()
        self._running: dict[str, _Context] = {}
        self._owner: dict[str, str] = {}  # job_id -> workspace_id (jobs created by this process)

    # ---- JobRunner port
    def submit(self, workspace_id: str, kind: str, fn: JobFn, *, cancellable: bool) -> Job:
        db = self._resolve_db(workspace_id)
        job_id = new_id()
        job = job_store.insert(db, workspace_id, job_id, kind, cancellable)
        ctx = _Context(db=db, job_id=job_id)
        with self._lock:
            self._running[job_id] = ctx
            self._owner[job_id] = workspace_id
        self._pool.submit(self._run, workspace_id, kind, fn, ctx)
        return job

    def get(self, workspace_id: str, job_id: str) -> Job:
        return job_store.get(self._resolve_db(workspace_id), workspace_id, job_id)

    def request_cancel(self, workspace_id: str, job_id: str) -> Job:
        db = self._resolve_db(workspace_id)
        job = job_store.get(db, workspace_id, job_id)
        if not job.cancellable or job.status.is_terminal:
            raise JobNotCancellableError(
                "job cannot be cancelled", {"jobId": job_id, "status": job.status.value}
            )
        with self._lock:
            ctx = self._running.get(job_id)
        if ctx is None:  # pragma: no cover - active row without a live context is recovered on open
            raise JobNotCancellableError("job is not running in this process", {"jobId": job_id})
        if job.status is not JobStatus.CANCELLING:
            job_store.set_fields(db, job_id, status=JobStatus.CANCELLING)
        ctx.cancel_event.set()
        return job_store.get(db, workspace_id, job_id)

    def locate(self, job_id: str) -> str:
        """This process's index first, then the workspaces opened in this process (their
        recovered/interrupted jobs). Jobs of never-opened workspaces are not reachable by id."""
        with self._lock:
            owner = self._owner.get(job_id)
        if owner is not None:
            return owner
        for ws_id in self._opened():
            try:
                self.get(ws_id, job_id)
            except NotFoundError:
                continue
            return ws_id
        raise NotFoundError("job not found", {"jobId": job_id})

    def shutdown(self, *, wait: bool = True) -> None:
        with self._lock:
            for ctx in self._running.values():
                ctx.cancel_event.set()
        self._pool.shutdown(wait=wait, cancel_futures=True)

    # ---- worker
    def _run(self, workspace_id: str, kind: str, fn: JobFn, ctx: _Context) -> None:
        db = ctx.db
        try:
            if ctx.cancel_requested:
                raise JobCancelledError
            job_store.set_fields(
                db, ctx.job_id, status=JobStatus.RUNNING, started_at=utc_now_iso(), heartbeat_at=utc_now_iso()
            )
            log.info("job.started", job_id=ctx.job_id, kind=kind, workspace_id=workspace_id)
            result = fn(ctx)
            if ctx.cancel_requested:
                raise JobCancelledError
            job_store.set_fields(
                db,
                ctx.job_id,
                status=JobStatus.SUCCEEDED,
                progress=1.0,
                result=result,
                finished_at=utc_now_iso(),
            )
            log.info("job.succeeded", job_id=ctx.job_id, kind=kind)
        except JobCancelledError:
            job_store.set_fields(db, ctx.job_id, status=JobStatus.CANCELLED, finished_at=utc_now_iso())
            log.info("job.cancelled", job_id=ctx.job_id, kind=kind)
        except BaseException as exc:
            job_store.set_fields(
                db, ctx.job_id, status=JobStatus.FAILED, error=_problem(exc), finished_at=utc_now_iso()
            )
            # exc_info only for unexpected errors; domain error details never contain cell values.
            log.error(
                "job.failed",
                job_id=ctx.job_id,
                kind=kind,
                error_type=type(exc).__name__,
                exc_info=not isinstance(exc, DomainError),
            )
        finally:
            with self._lock:
                self._running.pop(ctx.job_id, None)
