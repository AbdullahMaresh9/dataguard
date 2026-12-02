"""Workspace use cases (FR-01.01, DATABASE.md §7)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.domain.entities.audit import AuditChainVerification, AuditEntry, AuditFilter
from app.domain.entities.job import Job
from app.domain.entities.workspace import RecoveryReport, Workspace, WorkspaceStatus
from app.domain.errors import PreconditionRequiredError
from app.domain.interfaces.ports import (
    AuditReader,
    JobContext,
    JobRunner,
    Page,
    PageRequest,
    WorkspaceIntegrityChecker,
    WorkspaceRepository,
)
from app.domain.rules.naming import normalize_workspace_name

INTEGRITY_JOB_KIND = "workspace.integrity_check"


@dataclass(frozen=True, slots=True)
class WorkspaceChanges:
    name: str | None = None
    archived: bool | None = None


class WorkspaceService:
    def __init__(
        self,
        repo: WorkspaceRepository,
        audit: AuditReader,
        jobs: JobRunner,
        integrity: WorkspaceIntegrityChecker,
    ) -> None:
        self._repo = repo
        self._audit = audit
        self._jobs = jobs
        self._integrity = integrity

    # ---- queries
    def list(self, status: WorkspaceStatus | None, page: PageRequest) -> Page[Workspace]:
        return self._repo.list(status, page)

    def get(self, workspace_id: str) -> Workspace:
        return self._repo.get(workspace_id)

    def audit_page(
        self, workspace_id: str, page: PageRequest, filt: AuditFilter | None = None
    ) -> Page[AuditEntry]:
        self._repo.get(workspace_id)  # 404 for unknown ids, before touching any file
        return self._audit.page(workspace_id, page, None if filt is None or filt.empty else filt)

    def audit_event_types(self, workspace_id: str) -> Sequence[str]:
        self._repo.get(workspace_id)
        return self._audit.event_types(workspace_id)

    def verify_audit(self, workspace_id: str) -> AuditChainVerification:
        self._repo.get(workspace_id)
        return self._audit.verify(workspace_id)

    def job(self, job_id: str) -> Job:
        return self._jobs.get(self._jobs.locate(job_id), job_id)

    # ---- commands
    def create(self, name: str) -> Workspace:
        return self._repo.create(normalize_workspace_name(name))

    def update(
        self, workspace_id: str, changes: WorkspaceChanges, expected_revision: int | None
    ) -> Workspace:
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        name = normalize_workspace_name(changes.name) if changes.name is not None else None
        return self._repo.update(
            workspace_id, name=name, archived=changes.archived, expected_revision=expected_revision
        )

    def open(self, workspace_id: str) -> tuple[Workspace, RecoveryReport]:
        return self._repo.open(workspace_id)

    def start_integrity_check(self, workspace_id: str) -> Job:
        self._repo.get(workspace_id)

        def run(ctx: JobContext) -> dict[str, object]:
            return self._integrity.check(workspace_id, ctx)

        return self._jobs.submit(workspace_id, INTEGRITY_JOB_KIND, run, cancellable=True)

    def cancel_job(self, job_id: str) -> Job:
        return self._jobs.request_cancel(self._jobs.locate(job_id), job_id)
