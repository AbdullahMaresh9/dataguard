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
    DomainError,
    FileNotEditableError,
    PreservationRiskBlockedError,
    SaveInProgressError,
    ValidationFailedError,
)
from app.domain.interfaces.files import FileRepository, SaveCommit, WorkbookEngine, WorkspaceFiles
from app.domain.interfaces.ports import JobContext, JobRunner, WorkspaceRepository
from app.domain.rules.preservation import assess_cell_edit
from app.domain.value_objects.cell import CellValue

from .files import error_dict, version_relpath
from .operations import sheet_info

SAVE_JOB_KIND = "files.save"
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
    ) -> None:
        self._workspaces = workspaces
        self._repo = repo
        self._files = files
        self._engine = engine
        self._jobs = jobs
        self._new_id = new_id
        self._fault = fault_hook or (lambda _point: None)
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
