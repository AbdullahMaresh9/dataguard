"""Atomic single-file save (ARCHITECTURE.md §8, ADR-037, TEST G-prime).

``writing`` → (patch + verify into staging) → ``verified`` → promote to ``versions/`` →
one SQLite transaction (version row, pointer swap, operations committed, audit, journal) →
delete the superseded version file. Any failure before the commit point leaves the previous
version current and the pending operations untouched; recovery at boot handles crashes.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.domain.entities.files import FileFormat, FileStatus, RiskLevel, VersionInfo
from app.domain.entities.inspection import SavePlan, SheetInfo, SheetRow, SheetSavePlan
from app.domain.entities.job import Job
from app.domain.errors import (
    ConcurrencyConflictError,
    ConfirmationRequiredError,
    DomainError,
    FileNotEditableError,
    PreconditionRequiredError,
    PreservationRiskBlockedError,
    SaveInProgressError,
    ValidationFailedError,
    VerificationFailedError,
)
from app.domain.interfaces.editing import EditRepository, RestoreCommit
from app.domain.interfaces.files import FileRepository, SaveCommit, WorkbookEngine, WorkspaceFiles
from app.domain.interfaces.ports import JobContext, JobRunner, WorkspaceRepository
from app.domain.rules.preservation import assess_cell_edit
from app.domain.value_objects.cell import CellValue

from .files import error_dict, version_relpath
from .operations import sheet_info

SAVE_JOB_KIND = "files.save"
RESTORE_JOB_KIND = "files.restore_original"
FAULT_POINTS = ("after_write", "after_verify", "after_promote", "before_pointer_swap")
FaultHook = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class SaveStarted:
    job: Job
    save_id: str


class _NullSink:
    wants_rows = False  # manifest only: the inspector skips cell decoding

    def begin_sheet(self, sheet: SheetInfo) -> None:
        return None

    def row(self, row: SheetRow) -> None:
        return None

    def end_sheet(self, sheet: SheetInfo) -> None:
        return None


def _col_styles(features: dict[str, Any], cols: set[int]) -> dict[int, int]:
    out: dict[int, int] = {}
    for spec in features.get("cols", []):
        style = spec.get("style")
        if not style:
            continue
        for c in cols:
            if int(spec.get("min", 0)) <= c <= int(spec.get("max", 0)):
                out[c] = int(style)
    return out


class SaveService:
    def __init__(
        self,
        workspaces: WorkspaceRepository,
        repo: FileRepository,
        files: WorkspaceFiles,
        engine: WorkbookEngine,
        jobs: JobRunner,
        new_id: Callable[[], str],
        fault_hook: FaultHook | None = None,
        edits: EditRepository | None = None,
    ) -> None:
        self._workspaces = workspaces
        self._repo = repo
        self._files = files
        self._engine = engine
        self._jobs = jobs
        self._new_id = new_id
        self._fault = fault_hook or (lambda _point: None)
        self._edits = edits
        self._lock = threading.Lock()
        self._active: set[tuple[str, str]] = set()

    # ------------------------------------------------------------------ queries
    def active_count(self) -> int:
        with self._lock:
            return len(self._active)

    def status(self, save_id: str) -> dict[str, Any]:
        ws = self._repo.locate("save", save_id)
        return self._repo.get_save(ws, save_id)

    # ------------------------------------------------------------------ commands
    def start(self, workspace_id: str, file_id: str) -> SaveStarted:
        file = self._repo.get_file(workspace_id, file_id)
        if file.format is FileFormat.XLS:
            raise FileNotEditableError(
                "XLS files are read-only", {"fileId": file_id, "reason": "xls_read_only"}
            )
        if file.status not in (FileStatus.ANALYZED, FileStatus.HAS_ISSUES, FileStatus.PROCESSED):
            raise FileNotEditableError("file is not ready", {"fileId": file_id, "reason": file.status.value})
        if file.pending_changes == 0:
            raise ValidationFailedError(
                "nothing to save", {"fileId": file_id, "reason": "no_pending_changes"}
            )
        key = (workspace_id, file_id)
        with self._lock:
            if key in self._active:
                raise SaveInProgressError("a save of this file is already running", {"fileId": file_id})
            self._active.add(key)
        save_id = self._new_id()

        def run(ctx: JobContext) -> dict[str, Any]:
            try:
                return self.run(workspace_id, file_id, save_id, ctx)
            finally:
                with self._lock:
                    self._active.discard(key)

        try:
            job = self._jobs.submit(workspace_id, SAVE_JOB_KIND, run, cancellable=False)
        except BaseException:
            with self._lock:
                self._active.discard(key)
            raise
        return SaveStarted(job=job, save_id=save_id)

    def run(self, workspace_id: str, file_id: str, save_id: str, ctx: JobContext) -> dict[str, Any]:
        sc = self._repo.save_context(workspace_id, file_id)
        items = self._repo.pending_items(workspace_id, file_id)
        if not items:
            raise ValidationFailedError(
                "nothing to save", {"fileId": file_id, "reason": "no_pending_changes"}
            )
        fmt = sc.file.format
        ctx.report(0.05, "save.preflight")
        sheets = {s.id: s for s in self._repo.worksheets(workspace_id, file_id)}
        latest: dict[tuple[str, int, int], CellValue] = {}
        for it in items:  # ordered by operation seq: the last edit of a cell wins
            latest[(it.worksheet_id, it.row, it.col)] = it.new
        date_styles = frozenset(int(x) for x in sc.summary.get("dateStyles", []))
        per_sheet: dict[str, list[tuple[int, int, CellValue]]] = {}
        for (wid, row, col), value in latest.items():
            info = sheet_info(sheets[wid])
            blocked = [
                f
                for f in assess_cell_edit(fmt, info, row, col, None, value, date_styles)
                if f.level is RiskLevel.BLOCK
            ]
            if blocked:
                raise PreservationRiskBlockedError(
                    "edit would damage the workbook",
                    {"risks": [{"code": f.code, "sheet": f.sheet, "row": row, "col": col} for f in blocked]},
                )
            per_sheet.setdefault(wid, []).append((row, col, value))
        plan = SavePlan(
            format=fmt,
            main_part=sc.summary.get("mainPart"),
            date1904=bool(sc.summary.get("date1904")),
            has_formulas=int(sc.summary.get("formulaCount", 0)) > 0,
            calc_chain_part=sc.summary.get("calcChainPart"),
            csv_dialect=sc.csv_dialect,
            sheets=tuple(
                SheetSavePlan(
                    sheet_index=sheets[wid].index,
                    part=sheets[wid].features.get("part"),
                    col_styles=_col_styles(sheets[wid].features, {c for _r, c, _v in cells}),
                    cells=tuple(sorted(cells, key=lambda x: (x[0], x[1]))),
                )
                for wid, cells in per_sheet.items()
            ),
        )
        staged = self._files.staging_relpath(save_id, fmt.value)
        target = version_relpath(file_id, sc.base_version_no + 1, fmt)
        new_version_id = self._new_id()
        manifest_rel: str | None = None
        promoted = committed = False
        self._repo.begin_save(workspace_id, file_id, save_id, sc.base_version_id, staged)
        try:
            ctx.report(0.15, "save.writing")
            base_path = self._files.path(workspace_id, sc.base_relpath)
            staged_path = self._files.path(workspace_id, staged)
            artifact = self._engine.write_verified(
                base_path, staged_path, plan, on_written=lambda: self._fault("after_write")
            )
            self._fault("after_verify")
            self._repo.mark_save_verified(workspace_id, save_id, target, artifact.sha256)
            ctx.report(0.6, "save.manifest")
            probe = self._engine.probe(staged_path, fmt.value)
            first = next(iter(sheets.values()))
            inspection = self._engine.inspect(staged_path, probe, _NullSink(), sheet_name=first.name)
            manifest_rel, manifest_sha = self._files.write_manifest(
                workspace_id, new_version_id, inspection.manifest
            )
            ctx.report(0.8, "save.promoting")
            self._files.promote(workspace_id, staged, target)
            promoted = True
            self._fault("after_promote")
            self._fault("before_pointer_swap")
            version = self._repo.commit_save(
                workspace_id,
                SaveCommit(
                    save_id=save_id,
                    file_id=file_id,
                    new_version_id=new_version_id,
                    new_version_no=sc.base_version_no + 1,
                    relpath=target,
                    sha256=artifact.sha256,
                    size=artifact.size,
                    verification=artifact.verification,
                    manifest_relpath=manifest_rel,
                    manifest_sha256=manifest_sha,
                    inspection=inspection,
                    item_ids=tuple(i.id for i in items),
                    operation_ids=tuple(dict.fromkeys(i.operation_id for i in items)),
                ),
            )
            committed = True
        except BaseException as exc:
            if not committed:
                self._files.delete_derived(workspace_id, staged)
                if promoted:
                    self._files.delete_derived(workspace_id, target)
                if manifest_rel:
                    self._files.delete_derived(workspace_id, manifest_rel)
                err = (
                    error_dict(exc)
                    if isinstance(exc, DomainError)
                    else {"code": "INTERNAL_ERROR", "params": {}}
                )
                with contextlib.suppress(DomainError):
                    self._repo.abort_save(workspace_id, save_id, err)
            raise
        self._cleanup(workspace_id, sc.base_version_id)
        ctx.report(1.0, "save.done")
        return self._result(save_id, version, len(latest))

    # ------------------------------------------------------------------ restore original (ADR-037)
    def restore_preview(self, workspace_id: str, file_id: str) -> dict[str, int]:
        """What a restore would discard: cells that differ from the original, unsaved changes."""
        assert self._edits is not None
        file = self._repo.get_file(workspace_id, file_id)
        return {
            "editedCells": self._edits.edited_cell_count(workspace_id, file_id),
            "pendingChanges": file.pending_changes,
            "versionNo": file.current_version.version_no if file.current_version else 0,
        }

    def restore_original(
        self,
        workspace_id: str,
        file_id: str,
        confirm: bool,
        expected_revision: int | None,
        reason: str | None = None,
    ) -> SaveStarted:
        """New version = byte copy of the vault original; every edit of the file is discarded."""
        assert self._edits is not None
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        current = self._workspaces.get(workspace_id).revision
        if current is not None and current != expected_revision:
            raise ConcurrencyConflictError(current)
        file = self._repo.get_file(workspace_id, file_id)
        if file.format is FileFormat.XLS:
            raise FileNotEditableError(
                "XLS files are read-only", {"fileId": file_id, "reason": "xls_read_only"}
            )
        if file.status not in (FileStatus.ANALYZED, FileStatus.HAS_ISSUES, FileStatus.PROCESSED):
            raise FileNotEditableError("file is not ready", {"fileId": file_id, "reason": file.status.value})
        preview = self.restore_preview(workspace_id, file_id)
        same_bytes = file.current_version is not None and file.current_version.sha256 == file.sha256
        if same_bytes and preview["editedCells"] == 0 and preview["pendingChanges"] == 0:
            raise ValidationFailedError(
                "file is already the original", {"fileId": file_id, "reason": "no_changes"}
            )
        if not confirm:
            raise ConfirmationRequiredError("restoring the original discards every change", dict(preview))
        key = (workspace_id, file_id)
        with self._lock:
            if key in self._active:
                raise SaveInProgressError("a save of this file is already running", {"fileId": file_id})
            self._active.add(key)
        save_id = self._new_id()

        def run(ctx: JobContext) -> dict[str, Any]:
            try:
                return self.run_restore(workspace_id, file_id, save_id, ctx, reason)
            finally:
                with self._lock:
                    self._active.discard(key)

        try:
            job = self._jobs.submit(workspace_id, RESTORE_JOB_KIND, run, cancellable=False)
        except BaseException:
            with self._lock:
                self._active.discard(key)
            raise
        return SaveStarted(job=job, save_id=save_id)

    def run_restore(
        self, workspace_id: str, file_id: str, save_id: str, ctx: JobContext, reason: str | None = None
    ) -> dict[str, Any]:
        assert self._edits is not None
        sc = self._repo.save_context(workspace_id, file_id)
        fmt = sc.file.format
        staged = self._files.staging_relpath(save_id, fmt.value)
        target = version_relpath(file_id, sc.base_version_no + 1, fmt)
        new_version_id = self._new_id()
        manifest_rel: str | None = None
        promoted = committed = False
        self._edits.begin_restore(workspace_id, file_id, save_id, sc.base_version_id, staged)
        try:
            ctx.report(0.1, "restore.copying")
            copied = self._files.copy_to_version(workspace_id, sc.vault_relpath, staged)
            self._fault("after_write")
            if copied.sha256 != sc.file.sha256:
                raise VerificationFailedError(
                    "copy does not match the original", {"check": "original_sha256", "fileId": file_id}
                )
            self._fault("after_verify")
            self._repo.mark_save_verified(workspace_id, save_id, target, copied.sha256)
            ctx.report(0.4, "save.manifest")
            staged_path = self._files.path(workspace_id, staged)
            probe = self._engine.probe(staged_path, fmt.value)
            sheets = self._repo.worksheets(workspace_id, file_id)
            first = sheets[0].name if sheets else sc.file.display_name
            inspection = self._engine.inspect(staged_path, probe, _NullSink(), sheet_name=first)
            manifest_rel, manifest_sha = self._files.write_manifest(
                workspace_id, new_version_id, inspection.manifest
            )
            ctx.report(0.8, "save.promoting")
            self._files.promote(workspace_id, staged, target)
            promoted = True
            self._fault("after_promote")
            self._fault("before_pointer_swap")
            version = self._edits.commit_restore(
                workspace_id,
                RestoreCommit(
                    save_id=save_id,
                    file_id=file_id,
                    new_version_id=new_version_id,
                    new_version_no=sc.base_version_no + 1,
                    relpath=target,
                    sha256=copied.sha256,
                    size=copied.size,
                    verification={"checks": ["original_sha256"], "sha256": copied.sha256},
                    manifest_relpath=manifest_rel,
                    manifest_sha256=manifest_sha,
                    inspection=inspection,
                    reason=reason,
                ),
            )
            committed = True
        except BaseException as exc:
            if not committed:
                self._files.delete_derived(workspace_id, staged)
                if promoted:
                    self._files.delete_derived(workspace_id, target)
                if manifest_rel:
                    self._files.delete_derived(workspace_id, manifest_rel)
                err = (
                    error_dict(exc)
                    if isinstance(exc, DomainError)
                    else {"code": "INTERNAL_ERROR", "params": {}}
                )
                with contextlib.suppress(DomainError):
                    self._repo.abort_save(workspace_id, save_id, err)
            raise
        self._cleanup(workspace_id, sc.base_version_id)
        ctx.report(1.0, "save.done")
        return self._result(save_id, version, 0)

    def _cleanup(self, workspace_id: str, old_version_id: str) -> None:
        relpath = self._repo.purge_version(workspace_id, old_version_id)
        if relpath:
            self._files.delete_derived(workspace_id, relpath)

    @staticmethod
    def _result(save_id: str, version: VersionInfo, cells: int) -> dict[str, Any]:
        return {
            "saveId": save_id,
            "versionId": version.id,
            "versionNo": version.version_no,
            "sha256": version.sha256,
            "cellsWritten": cells,
        }
