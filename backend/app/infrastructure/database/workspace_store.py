"""Workspace repository: catalog.db registry + one workspace.db per workspace (ADR-003).

Consistency rules
* Every state change of a workspace is audited inside the same workspace.db transaction.
* The catalog mirrors name/status for listing. When both must change, the catalog commit happens
  inside the workspace.db transaction (just before it commits); if the final workspace.db commit
  ever failed, the next open re-syncs the catalog name from workspace.db, which is authoritative.
* Opening a workspace (first access in a process) = quick_check → migrate to head → recovery
  (orphaned jobs → interrupted) → catalog re-sync.
"""

from __future__ import annotations

import contextlib
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.domain.entities.audit import AuditEvent
from app.domain.entities.workspace import RecoveryReport, Workspace, WorkspaceStatus
from app.domain.errors import (
    ConcurrencyConflictError,
    NotFoundError,
    WorkspaceNameTakenError,
    WorkspaceUnavailableError,
)
from app.domain.interfaces.ports import Page, PageRequest
from app.infrastructure.clock_ids import from_iso, new_id, utc_now_iso
from app.infrastructure.database import job_store
from app.infrastructure.database.audit_store import append_audit
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.file_recovery import recover_files
from app.infrastructure.database.migrations.runner import head_revision, upgrade_to_head
from app.infrastructure.database.models.catalog import WorkspaceRegistryRow
from app.infrastructure.database.models.workspace import WorkspaceRow

log = structlog.get_logger(__name__)
WORKSPACE_DB = "workspace.db"


@dataclass(slots=True)
class _Handle:
    db: SqliteDatabase
    first_report: RecoveryReport | None


class SqliteWorkspaceRepository:
    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir.resolve()
        self._workspaces_dir = self._data_dir / "workspaces"
        db_dir = self._data_dir / "database"
        db_dir.mkdir(parents=True, exist_ok=True)
        self._workspaces_dir.mkdir(parents=True, exist_ok=True)
        self.catalog = SqliteDatabase(db_dir / "catalog.db")
        upgrade_to_head(self.catalog, "catalog", db_dir / "staging")
        self._handles: dict[str, _Handle] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def _root(self, row: WorkspaceRegistryRow) -> Path:
        root = (self._data_dir / row.root_relpath).resolve()
        if not root.is_relative_to(self._workspaces_dir):  # registry tampering guard
            raise WorkspaceUnavailableError("workspace path outside data directory", {"workspaceId": row.id})
        return root

    def _row(self, workspace_id: str) -> WorkspaceRegistryRow:
        with self.catalog.read() as s:
            row = s.get(WorkspaceRegistryRow, workspace_id)
        if row is None:
            raise NotFoundError("workspace not found", {"workspaceId": workspace_id})
        return row

    def _is_missing(self, row: WorkspaceRegistryRow) -> bool:
        try:
            return not (self._root(row) / WORKSPACE_DB).is_file()
        except WorkspaceUnavailableError:
            return True

    def _entity(self, row: WorkspaceRegistryRow, revision: int | None) -> Workspace:
        status = WorkspaceStatus.MISSING if self._is_missing(row) else WorkspaceStatus(row.status)
        return Workspace(
            id=row.id,
            name=row.name,
            status=status,
            schema_revision=row.schema_revision,
            created_at=from_iso(row.created_at),
            last_opened_at=from_iso(row.last_opened_at) if row.last_opened_at else None,
            revision=revision,
        )

    @staticmethod
    def _revision(db: SqliteDatabase) -> int:
        with db.read() as s:
            return int(s.execute(select(WorkspaceRow.revision)).scalar_one())

    def _handle(self, row: WorkspaceRegistryRow) -> _Handle:
        with self._lock:
            existing = self._handles.get(row.id)
            if existing is not None:
                return existing
            if self._is_missing(row):
                raise WorkspaceUnavailableError("workspace database is missing", {"workspaceId": row.id})
            root = self._root(row)
            db = SqliteDatabase(root / WORKSPACE_DB)
            try:
                if not db.quick_check():
                    raise WorkspaceUnavailableError("quick_check failed", {"workspaceId": row.id})
                migration = upgrade_to_head(db, "workspace", root / "staging")
                interrupted = job_store.mark_orphans_interrupted(db)
                aborted_saves, interrupted_imports = recover_files(db, root)
                with db.read() as s:
                    ws_name = s.execute(select(WorkspaceRow.name)).scalar_one()
            except BaseException:
                db.dispose()
                raise
            self._sync_catalog(row.id, ws_name, migration.to_revision)
            report = RecoveryReport(
                migrated_from=migration.from_revision,
                migrated_to=migration.to_revision,
                interrupted_jobs=interrupted,
                quick_check_ok=True,
                aborted_saves=aborted_saves,
                interrupted_imports=interrupted_imports,
            )
            if interrupted:
                log.warning(
                    "workspace.recovery.jobs_interrupted", workspace_id=row.id, count=len(interrupted)
                )
            handle = _Handle(db=db, first_report=report)
            self._handles[row.id] = handle
            return handle

    def _sync_catalog(self, workspace_id: str, ws_name: str, schema_revision: str) -> None:
        try:
            with self.catalog.write() as c:
                reg = c.get(WorkspaceRegistryRow, workspace_id)
                if reg is not None:
                    if reg.name != ws_name:
                        log.warning("workspace.catalog_resync", workspace_id=workspace_id)
                        reg.name = ws_name
                    reg.schema_revision = schema_revision
        except IntegrityError:
            log.error("workspace.catalog_resync_failed", workspace_id=workspace_id)

    def workspace_root(self, workspace_id: str) -> Path:
        """Folder of an *opened* workspace (opening runs migration + recovery first)."""
        row = self._row(workspace_id)
        self._handle(row)
        return self._root(row)

    def workspace_db(self, workspace_id: str) -> SqliteDatabase:
        return self._handle(self._row(workspace_id)).db

    def opened_ids(self) -> list[str]:
        with self._lock:
            return list(self._handles)

    def close(self) -> None:
        with self._lock:
            for h in self._handles.values():
                h.db.dispose()
            self._handles.clear()
        self.catalog.dispose()

    # ------------------------------------------------------------------ queries
    def list(self, status: WorkspaceStatus | None, page: PageRequest) -> Page[Workspace]:
        with self.catalog.read() as s:
            q = select(WorkspaceRegistryRow).order_by(WorkspaceRegistryRow.id)
            if status in (WorkspaceStatus.ACTIVE, WorkspaceStatus.ARCHIVED):
                q = q.where(WorkspaceRegistryRow.status == status.value)
            if page.cursor:
                q = q.where(WorkspaceRegistryRow.id > page.cursor)
            rows = list(s.execute(q.limit(page.limit + 1)).scalars())
        more = len(rows) > page.limit
        rows = rows[: page.limit]
        items = [self._entity(r, None) for r in rows]
        if status is WorkspaceStatus.MISSING:
            items = [w for w in items if w.status is WorkspaceStatus.MISSING]
        return Page(items=items, next_cursor=rows[-1].id if more else None)

    def get(self, workspace_id: str) -> Workspace:
        row = self._row(workspace_id)
        if self._is_missing(row):
            return self._entity(row, None)
        revision = self._revision(self._handle(row).db)
        return self._entity(self._row(workspace_id), revision)  # re-read: open may re-sync the name

    # ------------------------------------------------------------------ commands
    def _name_taken(self, name: str, exclude_id: str | None = None) -> bool:
        with self.catalog.read() as s:
            q = select(WorkspaceRegistryRow.id).where(
                WorkspaceRegistryRow.name == name, WorkspaceRegistryRow.status != "archived"
            )
            ids = set(s.execute(q).scalars())
        ids.discard(exclude_id or "")
        return bool(ids)

    def create(self, name: str) -> Workspace:
        if self._name_taken(name):
            raise WorkspaceNameTakenError("name already used", {"name": name})
        workspace_id = new_id()
        relpath = f"workspaces/{workspace_id}"
        root = self._data_dir / relpath
        root.mkdir(parents=True, exist_ok=False)
        db = SqliteDatabase(root / WORKSPACE_DB)
        now = utc_now_iso()
        try:
            migration = upgrade_to_head(db, "workspace", root / "staging")
            with db.write() as s:
                s.add(WorkspaceRow(id=workspace_id, name=name, settings_json="{}", created_at=now))
                s.flush()
                append_audit(s, AuditEvent(event_type="workspace.created", new_value=name), at=now)
            with self.catalog.write() as c:
                c.add(
                    WorkspaceRegistryRow(
                        id=workspace_id,
                        name=name,
                        root_relpath=relpath,
                        schema_revision=migration.to_revision,
                        status="active",
                        created_at=now,
                        last_opened_at=now,
                    )
                )
        except BaseException as exc:
            db.dispose()
            with contextlib.suppress(OSError):
                shutil.rmtree(root)
            if isinstance(exc, IntegrityError):
                raise WorkspaceNameTakenError("name already used", {"name": name}) from exc
            raise
        with self._lock:
            self._handles[workspace_id] = _Handle(
                db=db,
                first_report=RecoveryReport(None, migration.to_revision, (), True),
            )
        log.info("workspace.created", workspace_id=workspace_id)
        return self.get(workspace_id)

    def update(
        self, workspace_id: str, *, name: str | None, archived: bool | None, expected_revision: int
    ) -> Workspace:
        row = self._row(workspace_id)
        db = self._handle(row).db
        with db.write() as s:
            ws = s.execute(select(WorkspaceRow)).scalar_one()
            if ws.revision != expected_revision:
                raise ConcurrencyConflictError(ws.revision)
            new_name = name if name is not None and name != ws.name else None
            target_status = None if archived is None else ("archived" if archived else "active")
            new_status = target_status if target_status is not None and target_status != row.status else None
            if new_name is None and new_status is None:
                return self._entity(row, ws.revision)
            events: list[AuditEvent] = []
            final_name = new_name or ws.name
            # Names must be unique among non-archived workspaces only.
            if (new_status or row.status) == "active" and self._name_taken(final_name, workspace_id):
                raise WorkspaceNameTakenError("name already used", {"name": final_name})
            if new_name is not None:
                events.append(
                    AuditEvent(event_type="workspace.renamed", old_value=ws.name, new_value=new_name)
                )
                ws.name = new_name
            if new_status is not None:
                events.append(
                    AuditEvent(event_type="workspace.archived" if archived else "workspace.unarchived")
                )
            ws.revision += 1
            for e in events:
                append_audit(s, e)
            s.flush()
            try:
                with self.catalog.write() as c:
                    reg = c.get(WorkspaceRegistryRow, workspace_id)
                    if reg is None:  # pragma: no cover - removed concurrently
                        raise NotFoundError("workspace not found", {"workspaceId": workspace_id})
                    reg.name = ws.name
                    if new_status is not None:
                        reg.status = new_status
            except IntegrityError as exc:
                raise WorkspaceNameTakenError("name already used", {"name": ws.name}) from exc
            revision = ws.revision
        return self._entity(self._row(workspace_id), revision)

    def open(self, workspace_id: str) -> tuple[Workspace, RecoveryReport]:
        row = self._row(workspace_id)
        handle = self._handle(row)
        report = handle.first_report or RecoveryReport(
            migrated_from=row.schema_revision,
            migrated_to=row.schema_revision or head_revision("workspace"),
            interrupted_jobs=(),
            quick_check_ok=True,
        )
        handle.first_report = None  # the recovery report is returned once per process
        with self.catalog.write() as c:
            reg = c.get(WorkspaceRegistryRow, workspace_id)
            if reg is not None:
                reg.last_opened_at = utc_now_iso()
        return self.get(workspace_id), report
