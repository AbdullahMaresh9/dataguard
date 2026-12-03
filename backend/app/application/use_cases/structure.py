"""Delete whole rows or columns ("safe" mode, ADR-036 amended in Phase 8.1).

Preview -> confirmation -> one atomic version (same protocol as a save: staging, independent
verification, promote, one SQLite transaction). The deletion is refused, with the reasons, when
anything references positions we cannot move with certainty (formulas, tables, charts, ...).
Undo puts the previous version back (byte copy) and the records as they were; it is offered while
the deletion is still the latest change of the file.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.domain.entities.files import FileFormat, FileStatus, RiskLevel
from app.domain.entities.structure import Axis, StructureEditInfo, StructureSpec
from app.domain.errors import (
    ConcurrencyConflictError,
    ConfirmationRequiredError,
    DomainError,
    FileNotEditableError,
    NotFoundError,
    PreconditionRequiredError,
    PreservationRiskBlockedError,
    SaveInProgressError,
    UndoNotPossibleError,
    ValidationFailedError,
    VerificationFailedError,
)
from app.domain.interfaces.files import FileRepository, WorkbookEngine, WorkspaceFiles
from app.domain.interfaces.ports import JobContext, JobRunner, WorkspaceRepository
from app.domain.interfaces.structure import (
    StructureCommit,
    StructureRepository,
    StructureUndoCommit,
    StructureWriter,
)
from app.domain.rules.structure import assess_structure, normalise_indexes

from .files import error_dict, version_relpath
from .save import SaveStarted, _NullSink

STRUCTURE_JOB_KIND = "files.structure_delete"
STRUCTURE_UNDO_JOB_KIND = "files.structure_undo"
SAMPLE_LIMIT = 5


@dataclass(frozen=True, slots=True)
class StructureRequest:
    worksheet_id: str
    axis: Axis
    indexes: tuple[int, ...]


def _writer_key(reason: str) -> str:
    camel = "".join(w.capitalize() if i else w for i, w in enumerate(reason.split("_")))
    return f"risk.structure.writer.{camel}"


class StructureService:
    def __init__(
        self,
        workspaces: WorkspaceRepository,
        repo: FileRepository,
        structures: StructureRepository,
        files: WorkspaceFiles,
        engine: WorkbookEngine,
        writer: StructureWriter,
        jobs: JobRunner,
        new_id: Callable[[], str],
    ) -> None:
        self._workspaces = workspaces
        self._repo = repo
        self._structures = structures
        self._files = files
        self._engine = engine
        self._writer = writer
        self._jobs = jobs
        self._new_id = new_id
        self._lock = threading.Lock()
        self._active: set[tuple[str, str]] = set()

    # ------------------------------------------------------------------ preview
    def _check_file(self, workspace_id: str, file_id: str) -> Any:
        file = self._repo.get_file(workspace_id, file_id)
        if file.status not in (FileStatus.ANALYZED, FileStatus.HAS_ISSUES, FileStatus.PROCESSED):
            raise FileNotEditableError("file is not ready", {"fileId": file_id, "reason": file.status.value})
        return file

    def _spec(
        self, workspace_id: str, file_id: str, req: StructureRequest
    ) -> tuple[Any, Any, Any, StructureSpec]:
        file = self._check_file(workspace_id, file_id)
        sheet = next(
            (w for w in self._repo.worksheets(workspace_id, file_id) if w.id == req.worksheet_id), None
        )
        if sheet is None:
            raise NotFoundError("worksheet not found", {"worksheetId": req.worksheet_id})
        sc = self._repo.save_context(workspace_id, file_id)
        spec = StructureSpec(
            axis=req.axis,
            deleted=req.indexes,
            sheet_name=sheet.name,
            part=sheet.features.get("part"),
            main_part=sc.summary.get("mainPart"),
            csv_dialect=sc.csv_dialect,
        )
        return file, sheet, sc, spec

    @staticmethod
    def normalise(worksheet_id: str, axis: str, indexes: list[int]) -> StructureRequest:
        try:
            ax = Axis(axis)
            idx = normalise_indexes(indexes, ax)
        except ValueError as exc:
            raise ValidationFailedError(str(exc), {"field": "indexes"}) from exc
        return StructureRequest(worksheet_id=worksheet_id, axis=ax, indexes=idx)

    def preview(self, workspace_id: str, file_id: str, req: StructureRequest) -> dict[str, Any]:
        file, sheet, sc, spec = self._spec(workspace_id, file_id, req)
        removed = self._structures.removed_preview(
            workspace_id, sheet.id, req.axis, req.indexes, SAMPLE_LIMIT
        )
        flags = assess_structure(
            file.format,
            sheet.name,
            sheet.features,
            sc.summary,
            req.axis,
            req.indexes,
            sheet.header_row,
            removed.non_empty_cells,
        )
        blockers: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []
        for f in flags:
            item = {"code": f.code, "messageKey": f.reason_key, "params": dict(f.params)}
            (blockers if f.level is RiskLevel.BLOCK else warnings).append(item)
        adjustments: dict[str, int] = {}
        if file.format is not FileFormat.XLS:
            report = self._writer.plan(
                self._files.path(workspace_id, sc.base_relpath), file.format.value, spec
            )
            adjustments = dict(report.adjustments)
            known = {b["code"] for b in blockers}
            for b in report.blockers:
                reason = str(b.get("reason", ""))
                code = "STRUCT_" + reason.upper()
                if code in known:
                    continue
                known.add(code)
                params = {k: v for k, v in b.items() if k != "reason"}
                blockers.append({"code": code, "messageKey": _writer_key(reason), "params": params})
        if file.pending_changes:
            blockers.append(
                {
                    "code": "STRUCT_UNSAVED",
                    "messageKey": "risk.structure.unsaved",
                    "params": {"count": file.pending_changes},
                }
            )
        return {
            "fileId": file_id,
            "worksheetId": sheet.id,
            "sheet": sheet.name,
            "axis": req.axis.value,
            "indexes": list(req.indexes),
            "blockers": blockers,
            "warnings": warnings,
            "adjustments": adjustments,
            "removed": {
                "nonEmptyCells": removed.non_empty_cells,
                "records": removed.records,
                "headers": list(removed.headers),
                "samples": [{"index": i, "values": list(v)} for i, v in removed.samples],
            },
            "canApply": not blockers,
        }

    # ------------------------------------------------------------------ apply
    def _guard(self, workspace_id: str, expected_revision: int | None) -> None:
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        current = self._workspaces.get(workspace_id).revision
        if current is not None and current != expected_revision:
            raise ConcurrencyConflictError(current)

    def _submit(
        self, workspace_id: str, file_id: str, kind: str, body: Callable[[str, JobContext], Any]
    ) -> SaveStarted:
        key = (workspace_id, file_id)
        with self._lock:
            if key in self._active:
                raise SaveInProgressError("a save of this file is already running", {"fileId": file_id})
            self._active.add(key)
        save_id = self._new_id()

        def run(ctx: JobContext) -> dict[str, Any]:
            try:
                result: dict[str, Any] = body(save_id, ctx)
                return result
            finally:
                with self._lock:
                    self._active.discard(key)

        try:
            job = self._jobs.submit(workspace_id, kind, run, cancellable=False)
        except BaseException:
            with self._lock:
                self._active.discard(key)
            raise
        return SaveStarted(job=job, save_id=save_id)

    def apply(
        self,
        workspace_id: str,
        file_id: str,
        req: StructureRequest,
        confirm: bool,
        expected_revision: int | None,
    ) -> SaveStarted:
        self._guard(workspace_id, expected_revision)
        preview = self.preview(workspace_id, file_id, req)
        if preview["blockers"]:
            raise PreservationRiskBlockedError(
                "deletion cannot be done safely", {"blockers": preview["blockers"]}
            )
        if not confirm:
            raise ConfirmationRequiredError(
                "deleting rows or columns needs confirmation",
                {"axis": req.axis.value, "count": len(req.indexes)},
            )
        return self._submit(
            workspace_id,
            file_id,
            STRUCTURE_JOB_KIND,
            lambda save_id, ctx: self.run(workspace_id, file_id, req, save_id, ctx, preview),
        )

    def _finish(
        self,
        workspace_id: str,
        staged: str,
        target: str,
        manifest_rel: str | None,
        promoted: bool,
        save_id: str,
        exc: BaseException,
    ) -> None:
        self._files.delete_derived(workspace_id, staged)
        if promoted:
            self._files.delete_derived(workspace_id, target)
        if manifest_rel:
            self._files.delete_derived(workspace_id, manifest_rel)
        err = error_dict(exc) if isinstance(exc, DomainError) else {"code": "INTERNAL_ERROR", "params": {}}
        with contextlib.suppress(DomainError):
            self._repo.abort_save(workspace_id, save_id, err)

    def _purge(self, workspace_id: str, relpaths: list[str]) -> None:
        for rel in relpaths:
            with contextlib.suppress(OSError, DomainError):
                self._files.delete_derived(workspace_id, rel)

    def run(
        self,
        workspace_id: str,
        file_id: str,
        req: StructureRequest,
        save_id: str,
        ctx: JobContext,
        preview: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        file, sheet, sc, spec = self._spec(workspace_id, file_id, req)
        fmt = file.format
        if fmt is FileFormat.XLS:
            raise FileNotEditableError(
                "XLS files are read-only", {"fileId": file_id, "reason": "xls_read_only"}
            )
        staged = self._files.staging_relpath(save_id, fmt.value)
        target = version_relpath(file_id, sc.base_version_no + 1, fmt)
        new_version_id = self._new_id()
        manifest_rel: str | None = None
        promoted = False
        self._structures.begin_structure(workspace_id, file_id, save_id, sc.base_version_id, staged)
        try:
            ctx.report(0.1, "structure.writing")
            report, verification, sha, size = self._writer.write(
                self._files.path(workspace_id, sc.base_relpath),
                self._files.path(workspace_id, staged),
                fmt.value,
                spec,
            )
            self._repo.mark_save_verified(workspace_id, save_id, target, sha)
            ctx.report(0.6, "save.manifest")
            staged_path = self._files.path(workspace_id, staged)
            probe = self._engine.probe(staged_path, fmt.value)
            inspection = self._engine.inspect(staged_path, probe, _NullSink(), sheet_name=sheet.name)
            manifest_rel, manifest_sha = self._files.write_manifest(
                workspace_id, new_version_id, inspection.manifest
            )
            ctx.report(0.8, "save.promoting")
            self._files.promote(workspace_id, staged, target)
            promoted = True
            version, purge = self._structures.commit_structure(
                workspace_id,
                StructureCommit(
                    save_id=save_id,
                    file_id=file_id,
                    worksheet_id=sheet.id,
                    axis=req.axis,
                    indexes=req.indexes,
                    new_version_id=new_version_id,
                    new_version_no=sc.base_version_no + 1,
                    relpath=target,
                    sha256=sha,
                    size=size,
                    verification=verification,
                    manifest_relpath=manifest_rel,
                    manifest_sha256=manifest_sha,
                    inspection=inspection,
                    report={
                        "adjustments": report.adjustments,
                        "removedCells": report.removed_cells,
                        "warnings": [w["code"] for w in (preview or {}).get("warnings", [])],
                    },
                    base_relpath=sc.base_relpath,
                ),
            )
        except BaseException as exc:
            self._finish(workspace_id, staged, target, manifest_rel, promoted, save_id, exc)
            raise
        self._purge(workspace_id, purge)
        ctx.report(1.0, "save.done")
        return {
            "saveId": save_id,
            "versionId": version.id,
            "versionNo": version.version_no,
            "sha256": version.sha256,
            "axis": req.axis.value,
            "deleted": len(req.indexes),
        }

    # ------------------------------------------------------------------ undo
    def last_edit(self, workspace_id: str, file_id: str) -> StructureEditInfo | None:
        return self._structures.last_edit(workspace_id, file_id)

    def undo(
        self, workspace_id: str, file_id: str, edit_id: str, expected_revision: int | None
    ) -> SaveStarted:
        self._guard(workspace_id, expected_revision)
        file = self._check_file(workspace_id, file_id)
        edit, _rel, sha = self._structures.get_edit(workspace_id, edit_id)
        if edit.file_id != file_id:
            raise NotFoundError("structure edit not found", {"editId": edit_id})
        if not edit.undoable or not sha:
            raise UndoNotPossibleError("the deletion is no longer the latest change", {"editId": edit_id})
        if file.pending_changes:
            raise UndoNotPossibleError(
                "the file has unsaved changes", {"editId": edit_id, "reason": "unsaved"}
            )
        return self._submit(
            workspace_id,
            file_id,
            STRUCTURE_UNDO_JOB_KIND,
            lambda save_id, ctx: self.run_undo(workspace_id, file_id, edit_id, save_id, ctx),
        )

    def run_undo(
        self, workspace_id: str, file_id: str, edit_id: str, save_id: str, ctx: JobContext
    ) -> dict[str, Any]:
        edit, base_rel, base_sha = self._structures.get_edit(workspace_id, edit_id)
        sc = self._repo.save_context(workspace_id, file_id)
        fmt = sc.file.format
        sheet_name = next(
            (w.name for w in self._repo.worksheets(workspace_id, file_id) if w.id == edit.worksheet_id),
            sc.file.display_name,
        )
        staged = self._files.staging_relpath(save_id, fmt.value)
        target = version_relpath(file_id, sc.base_version_no + 1, fmt)
        new_version_id = self._new_id()
        manifest_rel: str | None = None
        promoted = False
        self._structures.begin_structure(workspace_id, file_id, save_id, sc.base_version_id, staged)
        try:
            ctx.report(0.1, "structure.undo")
            copied = self._files.copy_to_version(workspace_id, base_rel, staged)
            if copied.sha256 != base_sha:
                raise VerificationFailedError(
                    "copy does not match the previous version", {"check": "base_sha256"}
                )
            self._repo.mark_save_verified(workspace_id, save_id, target, copied.sha256)
            staged_path = self._files.path(workspace_id, staged)
            probe = self._engine.probe(staged_path, fmt.value)
            inspection = self._engine.inspect(staged_path, probe, _NullSink(), sheet_name=sheet_name)
            manifest_rel, manifest_sha = self._files.write_manifest(
                workspace_id, new_version_id, inspection.manifest
            )
            self._files.promote(workspace_id, staged, target)
            promoted = True
            version, purge = self._structures.commit_undo(
                workspace_id,
                StructureUndoCommit(
                    edit_id=edit_id,
                    save_id=save_id,
                    file_id=file_id,
                    new_version_id=new_version_id,
                    new_version_no=sc.base_version_no + 1,
                    relpath=target,
                    sha256=copied.sha256,
                    size=copied.size,
                    manifest_relpath=manifest_rel,
                    manifest_sha256=manifest_sha,
                    inspection=inspection,
                ),
            )
        except BaseException as exc:
            self._finish(workspace_id, staged, target, manifest_rel, promoted, save_id, exc)
            raise
        self._purge(workspace_id, purge)
        ctx.report(1.0, "save.done")
        return {
            "saveId": save_id,
            "versionId": version.id,
            "versionNo": version.version_no,
            "sha256": version.sha256,
            "undone": edit_id,
        }
