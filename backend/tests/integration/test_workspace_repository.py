"""Workspace repository: atomic audited updates, optimistic concurrency, recovery (Q partial)."""

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.domain.entities.job import JobStatus
from app.domain.entities.workspace import WorkspaceStatus
from app.domain.errors import (
    ConcurrencyConflictError,
    NotFoundError,
    WorkspaceNameTakenError,
    WorkspaceUnavailableError,
)
from app.domain.interfaces.ports import PageRequest
from app.infrastructure.database import audit_store
from app.infrastructure.database.models.catalog import WorkspaceRegistryRow
from app.infrastructure.database.models.workspace import JobRow
from app.infrastructure.database.workspace_store import SqliteWorkspaceRepository


@pytest.fixture
def repo(tmp_path: Path) -> Iterator[SqliteWorkspaceRepository]:
    r = SqliteWorkspaceRepository(tmp_path / "data")
    yield r
    r.close()


def _events(repo: SqliteWorkspaceRepository, ws_id: str) -> list[str]:
    page = audit_store.read_page(repo.workspace_db(ws_id), PageRequest(limit=500))
    return [e.event.event_type for e in reversed(page.items)]


def test_create_lays_out_folder_and_audits(repo: SqliteWorkspaceRepository, tmp_path: Path) -> None:
    ws = repo.create("الطلاب")
    assert ws.revision == 0 and ws.status is WorkspaceStatus.ACTIVE
    assert (tmp_path / "data" / "workspaces" / ws.id / "workspace.db").is_file()
    assert _events(repo, ws.id) == ["workspace.created"]
    assert audit_store.verify(repo.workspace_db(ws.id)).valid


def test_names_unique_among_non_archived(repo: SqliteWorkspaceRepository) -> None:
    a = repo.create("A")
    with pytest.raises(WorkspaceNameTakenError):
        repo.create("A")
    repo.update(a.id, name=None, archived=True, expected_revision=0)
    b = repo.create("A")  # archived names may be reused
    with pytest.raises(WorkspaceNameTakenError):
        repo.update(a.id, name=None, archived=False, expected_revision=1)  # unarchive would collide
    repo.update(b.id, name="B", archived=None, expected_revision=0)
    assert repo.update(a.id, name=None, archived=False, expected_revision=1).status is WorkspaceStatus.ACTIVE


def test_stale_revision_rejected_without_side_effects(repo: SqliteWorkspaceRepository) -> None:
    ws = repo.create("A")
    repo.update(ws.id, name="B", archived=None, expected_revision=0)
    with pytest.raises(ConcurrencyConflictError) as exc:
        repo.update(ws.id, name="C", archived=None, expected_revision=0)
    assert exc.value.current_revision == 1
    assert repo.get(ws.id).name == "B"
    assert _events(repo, ws.id) == ["workspace.created", "workspace.renamed"]


def test_failed_catalog_write_rolls_back_workspace_change(repo: SqliteWorkspaceRepository) -> None:
    a = repo.create("A")
    b = repo.create("B")
    # Bypass the pre-check so the catalog unique index itself rejects the name inside the transaction.
    repo._name_taken = lambda *_a, **_k: False  # type: ignore[method-assign]
    with pytest.raises(WorkspaceNameTakenError):
        repo.update(b.id, name="A", archived=None, expected_revision=0)
    assert repo.get(b.id).name == "B" and repo.get(b.id).revision == 0
    assert _events(repo, b.id) == ["workspace.created"]
    assert repo.get(a.id).name == "A"


def test_noop_update_does_not_bump_revision(repo: SqliteWorkspaceRepository) -> None:
    ws = repo.create("A")
    assert repo.update(ws.id, name="A", archived=False, expected_revision=0).revision == 0


def test_unknown_workspace(repo: SqliteWorkspaceRepository) -> None:
    with pytest.raises(NotFoundError):
        repo.get("01NOPE")


def test_missing_folder_is_reported_not_deleted(repo: SqliteWorkspaceRepository, tmp_path: Path) -> None:
    ws = repo.create("A")
    repo.close()
    shutil.rmtree(tmp_path / "data" / "workspaces" / ws.id)
    fresh = SqliteWorkspaceRepository(tmp_path / "data")
    try:
        assert fresh.get(ws.id).status is WorkspaceStatus.MISSING
        assert [w.id for w in fresh.list(WorkspaceStatus.MISSING, PageRequest()).items] == [ws.id]
        with pytest.raises(WorkspaceUnavailableError):
            fresh.open(ws.id)
        with fresh.catalog.read() as s:
            assert s.get(WorkspaceRegistryRow, ws.id) is not None
    finally:
        fresh.close()


def test_recovery_marks_orphaned_jobs_interrupted(repo: SqliteWorkspaceRepository, tmp_path: Path) -> None:
    ws = repo.create("A")
    with repo.workspace_db(ws.id).write() as s:
        for job_id, status in (("j-run", "running"), ("j-q", "queued"), ("j-ok", "succeeded")):
            s.add(JobRow(id=job_id, kind="k", status=status, progress=0.3, cancellable=True, created_at="t"))
    repo.close()  # simulates the process dying with active jobs

    fresh = SqliteWorkspaceRepository(tmp_path / "data")
    try:
        _ws, report = fresh.open(ws.id)
        assert set(report.interrupted_jobs) == {"j-run", "j-q"} and report.quick_check_ok
        with fresh.workspace_db(ws.id).read() as s:
            statuses = {r.id: r.status for r in s.execute(select(JobRow.id, JobRow.status))}
        assert statuses == {"j-run": JobStatus.INTERRUPTED, "j-q": JobStatus.INTERRUPTED, "j-ok": "succeeded"}
        assert _events(fresh, ws.id)[-1] == "jobs.interrupted"
        assert audit_store.verify(fresh.workspace_db(ws.id)).valid
        assert fresh.open(ws.id)[1].interrupted_jobs == ()  # reported once
    finally:
        fresh.close()


def test_catalog_name_resynced_from_workspace_db(repo: SqliteWorkspaceRepository, tmp_path: Path) -> None:
    ws = repo.create("A")
    repo.close()
    fresh = SqliteWorkspaceRepository(tmp_path / "data")
    try:
        with fresh.catalog.write() as s:
            s.execute(text("UPDATE workspace_registry SET name = 'stale'"))
        fresh.open(ws.id)
        assert fresh.get(ws.id).name == "A"
    finally:
        fresh.close()
