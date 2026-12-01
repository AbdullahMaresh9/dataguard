"""Composition root: builds the object graph for one server process (ADR-001).

The API layer only sees ``Container`` and application services; it never imports infrastructure.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.application.use_cases.workspaces import WorkspaceService
from app.core.config import Settings
from app.infrastructure.database.audit_store import SqliteAuditReader
from app.infrastructure.database.integrity import SqliteIntegrityChecker
from app.infrastructure.database.workspace_store import SqliteWorkspaceRepository
from app.security.host_origin import OriginPolicy
from app.security.tokens import SessionAuthority
from app.workers.job_runner import ThreadJobRunner


@dataclass(slots=True)
class Container:
    settings: Settings
    auth: SessionAuthority
    policy: OriginPolicy
    workspaces: WorkspaceService
    _repo: SqliteWorkspaceRepository
    _jobs: ThreadJobRunner
    shutdown_requested: bool = field(default=False)

    def close(self) -> None:
        self._jobs.shutdown(wait=True)
        self._repo.close()


def build_container(settings: Settings, auth: SessionAuthority | None = None) -> Container:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    repo = SqliteWorkspaceRepository(settings.data_dir)
    jobs = ThreadJobRunner(repo.workspace_db, repo.opened_ids, max_workers=settings.job_workers)
    service = WorkspaceService(
        repo=repo,
        audit=SqliteAuditReader(repo.workspace_db),
        jobs=jobs,
        integrity=SqliteIntegrityChecker(repo),
    )
    extra = (settings.dev_origin,) if settings.dev_origin else ()
    return Container(
        settings=settings,
        auth=auth or SessionAuthority(),
        policy=OriginPolicy.for_port(settings.port, extra),
        workspaces=service,
        _repo=repo,
        _jobs=jobs,
    )
