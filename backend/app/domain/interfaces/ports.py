"""Ports implemented by infrastructure and consumed by the application layer (ADR-001)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from app.domain.entities.audit import AuditChainVerification, AuditEntry, AuditFilter
from app.domain.entities.job import Job
from app.domain.entities.workspace import RecoveryReport, Workspace, WorkspaceStatus


@dataclass(frozen=True, slots=True)
class PageRequest:
    limit: int = 50
    cursor: str | None = None


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: Sequence[T]
    next_cursor: str | None


class WorkspaceRepository(Protocol):
    """Catalog + per-workspace database. Every state change is audited inside the same
    workspace.db transaction that performs it."""

    def list(self, status: WorkspaceStatus | None, page: PageRequest) -> Page[Workspace]: ...

    def get(self, workspace_id: str) -> Workspace: ...

    def create(self, name: str) -> Workspace: ...

    def update(
        self, workspace_id: str, *, name: str | None, archived: bool | None, expected_revision: int
    ) -> Workspace:
        """Rename and/or (un)archive atomically. Raises ConcurrencyConflictError on a stale revision."""
        ...

    def open(self, workspace_id: str) -> tuple[Workspace, RecoveryReport]: ...


class AuditReader(Protocol):
    def page(
        self, workspace_id: str, page: PageRequest, filt: AuditFilter | None = None
    ) -> Page[AuditEntry]: ...

    def event_types(self, workspace_id: str) -> list[str]: ...

    def verify(self, workspace_id: str) -> AuditChainVerification: ...


class JobContext(Protocol):
    """Handed to a running job: progress reporting and cooperative cancellation."""

    def report(self, progress: float, stage_key: str | None = None) -> None: ...

    @property
    def cancel_requested(self) -> bool: ...

    def raise_if_cancelled(self) -> None:
        """Raise ``JobCancelledError`` if cancellation was requested (call between steps)."""
        ...


JobFn = Callable[[JobContext], dict[str, Any]]


class JobRunner(Protocol):
    def submit(self, workspace_id: str, kind: str, fn: JobFn, *, cancellable: bool) -> Job: ...

    def get(self, workspace_id: str, job_id: str) -> Job: ...

    def request_cancel(self, workspace_id: str, job_id: str) -> Job: ...

    def locate(self, job_id: str) -> str:
        """Workspace id owning ``job_id`` (jobs live in workspace.db). Raises NotFoundError."""
        ...


class WorkspaceIntegrityChecker(Protocol):
    """Full integrity check of a workspace (DATABASE.md §7): SQLite integrity, foreign keys and the
    audit hash chain. Runs as a cancellable job."""

    def check(self, workspace_id: str, ctx: JobContext) -> dict[str, Any]: ...
