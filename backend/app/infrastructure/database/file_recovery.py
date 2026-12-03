"""Recovery on workspace open (ARCHITECTURE.md §8, ADR-037, TEST G'/Q).

Runs before the workspace serves any request in this process, so nothing can be in flight:
* ``save_journal`` rows in ``writing``/``verified`` → ``aborted``; their staged/promoted files are
  deleted unless a version row references them. Pending operations stay ``applied`` (re-savable).
* superseded versions whose files survived a crash between commit and cleanup are purged;
* orphan files in ``staging/``, ``versions/``, ``manifests/`` and ``exports/`` are deleted;
* exports cut short → ``failed``; their temp file in the export folder is removed (TEST P);
* imports cut short (``new``/``analyzing``) → ``failed`` with ``IMPORT_INTERRUPTED``; partial
  extraction rows are removed so a re-analysis starts clean.
The vault (``vault/originals``) is never touched.
"""

from __future__ import annotations

import contextlib
from pathlib import Path

import structlog
from sqlalchemy import delete, func, select, update

from app.domain.entities.audit import AuditEvent, AuditResult
from app.infrastructure.clock_ids import utc_now_iso
from app.infrastructure.database.audit_store import append_audit
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.export_store import recover_exports
from app.infrastructure.database.file_store import dumps
from app.infrastructure.database.models.files import (
    OperationItemRow,
    RecordRow,
    SaveJournalRow,
    SourceFileRow,
    ViewRowRow,
    ViewSnapshotRow,
    WorkbookManifestRow,
    WorkbookVersionRow,
    WorkingCopyRow,
    WorksheetColumnRow,
    WorksheetRow,
)
from app.infrastructure.database.models.matching import MatchingRunRow
from app.infrastructure.database.models.quality import CleaningRunRow, ValidationRunRow
from app.infrastructure.database.structure_store import keep_versions

log = structlog.get_logger(__name__)


def _unlink(root: Path, relpath: str | None) -> None:
    if not relpath:
        return
    path = (root / relpath).resolve()
    if not path.is_relative_to(root.resolve()) or path.is_relative_to((root / "vault").resolve()):
        return
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


def recover_files(db: SqliteDatabase, root: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    aborted: list[str] = []
    interrupted: list[str] = []
    with db.write() as s:
        # Grid views are snapshots of one session; positions are rebuilt on demand.
        s.execute(delete(ViewRowRow))
        s.execute(delete(ViewSnapshotRow))
        # Quality runs die with the process that ran them (their partial results stay listed).
        for model in (ValidationRunRow, CleaningRunRow, MatchingRunRow):
            s.execute(
                update(model)
                .where(model.status.in_(("queued", "running")))
                .values(status="failed", stats_json='{"error":"interrupted"}', finished_at=utc_now_iso())
            )
        referenced = set(s.execute(select(WorkbookVersionRow.relpath)).scalars())
        for j in s.execute(
            select(SaveJournalRow).where(SaveJournalRow.state.in_(("writing", "verified")))
        ).scalars():
            _unlink(root, j.staged_relpath)
            if j.target_relpath and j.target_relpath not in referenced:
                _unlink(root, j.target_relpath)
            j.state = "aborted"
            j.error_json = dumps({"code": "SAVE_INTERRUPTED", "messageKey": "errors.save.interrupted"})
            j.updated_at = utc_now_iso()
            append_audit(
                s,
                AuditEvent(
                    event_type="file.save_aborted",
                    source_file_id=j.source_file_id,
                    result=AuditResult.FAILURE,
                    detail={"saveId": j.id, "stage": "recovery"},
                ),
            )
            aborted.append(j.id)
        current = set(s.execute(select(WorkingCopyRow.current_version_id)).scalars()) | keep_versions(s)
        for v in s.execute(
            select(WorkbookVersionRow).where(WorkbookVersionRow.purged_at.is_(None))
        ).scalars():
            if v.id not in current:
                _unlink(root, v.relpath)
                v.purged_at = utc_now_iso()
        for f in s.execute(
            select(SourceFileRow).where(SourceFileRow.status.in_(("new", "analyzing")))
        ).scalars():
            used = s.execute(
                select(func.count())
                .select_from(OperationItemRow)
                .where(OperationItemRow.source_file_id == f.id)
            ).scalar_one()
            if not used:
                ws_ids = list(
                    s.execute(select(WorksheetRow.id).where(WorksheetRow.source_file_id == f.id)).scalars()
                )
                if ws_ids:
                    s.execute(delete(RecordRow).where(RecordRow.worksheet_id.in_(ws_ids)))
                    s.execute(delete(WorksheetColumnRow).where(WorksheetColumnRow.worksheet_id.in_(ws_ids)))
                    s.execute(delete(WorksheetRow).where(WorksheetRow.id.in_(ws_ids)))
            f.status = "failed"
            f.error_json = dumps({"code": "IMPORT_INTERRUPTED", "messageKey": "errors.import.interrupted"})
            append_audit(
                s,
                AuditEvent(
                    event_type="file.analysis_interrupted",
                    source_file_id=f.id,
                    result=AuditResult.FAILURE,
                ),
            )
            interrupted.append(f.id)
        live_versions = set(
            s.execute(
                select(WorkbookVersionRow.relpath).where(WorkbookVersionRow.purged_at.is_(None))
            ).scalars()
        )
        live_manifests = set(s.execute(select(WorkbookManifestRow.relpath)).scalars())
        export_temps, live_exports = recover_exports(s)
    _sweep(root, "versions", live_versions)
    _sweep(root, "manifests", live_manifests)
    _sweep(root, "staging", set())
    _sweep(root, "exports", live_exports)
    for temp in export_temps:
        _unlink_export_temp(temp)
    if aborted or interrupted:
        log.warning(
            "workspace.recovery.files", aborted_saves=len(aborted), interrupted_imports=len(interrupted)
        )
    return tuple(aborted), tuple(interrupted)


def _unlink_export_temp(path_str: str) -> None:
    """A temp file an interrupted export left in the export folder (``.<name>.<hex>.tmp`` only)."""
    path = Path(path_str)
    if path.is_absolute() and path.name.startswith(".") and path.name.endswith(".tmp"):
        with contextlib.suppress(OSError):
            path.unlink()


def _sweep(root: Path, folder: str, keep: set[str]) -> None:
    base = root / folder
    if not base.is_dir():
        return
    for path in base.rglob("*"):
        if path.is_file() and path.relative_to(root).as_posix() not in keep:
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
