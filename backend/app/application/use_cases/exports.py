"""Export of the corrected file (SRS FR-12, API_CONTRACTS.md §12, TEST H/I/P).

``POST /exports`` → job: copy (or convert, XLS) the current *saved* version into staging → verify
independently → publish: a download copy under ``exports/`` or an atomic rename into the export
folder configured in the settings. The source version, the vault original and the workspace are
never modified; undo/redo do not touch completed exports. Writes outside the data folder are only
allowed inside the configured export folder (Path Guard, ADR-017 §7).
"""

from __future__ import annotations

import contextlib
import errno
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.domain.entities.export import (
    ExportFolder,
    ExportFormat,
    ExportJob,
    ExportStatus,
    ExportTarget,
    ExportType,
)
from app.domain.entities.files import FileFormat, FileStatus
from app.domain.entities.job import Job
from app.domain.entities.workspace import WorkspaceStatus
from app.domain.errors import (
    ConfirmationRequiredError,
    DomainError,
    ExportNotReadyError,
    ExportSourceChangedError,
    ExportTargetError,
    ExportVerificationFailedError,
    FileNotEditableError,
    PathNotAllowedError,
    UnsavedChangesError,
    ValidationFailedError,
    VerificationFailedError,
    WorkspaceArchivedError,
)
from app.domain.interfaces.exports import AppSettingsStore, ExportFiles, ExportRepository, ExportWriter
from app.domain.interfaces.files import FileRepository, WorkspaceFiles
from app.domain.interfaces.ports import JobContext, JobRunner, WorkspaceRepository
from app.domain.rules.export_naming import export_file_name
from app.security.path_policy import PathGuard

from .files import error_dict

EXPORT_JOB_KIND = "exports.run"
FOLDER_SETTING = "export.folder"
KEEP_DOWNLOADS = 10  # newest download copies kept per workspace; older ones are cleaned up
READY = (FileStatus.ANALYZED, FileStatus.HAS_ISSUES, FileStatus.PROCESSED)
EXPORT_FAULT_POINTS = ("export_after_verify", "export_before_publish")
MEDIA_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    "csv": "text/csv",
}


@dataclass(frozen=True, slots=True)
class ExportRequest:
    file_id: str
    format: str
    target: ExportTarget
    file_name: str | None = None
    overwrite: bool = False


@dataclass(frozen=True, slots=True)
class ExportStarted:
    export: ExportJob
    job: Job


@dataclass(frozen=True, slots=True)
class DownloadFile:
    path: Path
    file_name: str
    media_type: str


class ExportService:
    def __init__(
        self,
        *,
        workspaces: WorkspaceRepository,
        files_repo: FileRepository,
        exports: ExportRepository,
        files: WorkspaceFiles,
        writer: ExportWriter,
        out: ExportFiles,
        settings: AppSettingsStore,
        jobs: JobRunner,
        new_id: Callable[[], str],
        now: Callable[[], str],
        data_dir: Path,
        default_folder: Path,
        fault_hook: Callable[[str], None] | None = None,
    ) -> None:
        self._workspaces = workspaces
        self._files_repo = files_repo
        self._exports = exports
        self._files = files
        self._writer = writer
        self._out = out
        self._settings = settings
        self._jobs = jobs
        self._new_id = new_id
        self._now = now
        self._data_dir = data_dir.resolve()
        self._default_folder = default_folder
        self._fault = fault_hook or (lambda _point: None)

    # ------------------------------------------------------------------ export folder (settings)
    def folder(self) -> ExportFolder:
        stored = self._settings.get(FOLDER_SETTING)
        if isinstance(stored, str) and stored:
            return ExportFolder(path=stored, is_default=False)
        return ExportFolder(path=str(self._default_folder), is_default=True)

    def set_folder(self, path: str | None) -> ExportFolder:
        """Typed by the user in the settings page (no OS dialogs, ADR-035)."""
        if path is None or not path.strip():
            self._settings.set(FOLDER_SETTING, None)
            return self.folder()
        raw = path.strip()
        resolved = PathGuard([Path(raw)]).check(raw)  # absolute, no '..', no ADS, no device names
        if resolved == self._data_dir or resolved.is_relative_to(self._data_dir):
            raise ExportTargetError(
                "export folder inside the application data", {"reason": "inside_app_data"}
            )
        folder = self._out.prepare_folder(resolved)
        self._settings.set(FOLDER_SETTING, str(folder))
        return ExportFolder(path=str(folder), is_default=False)

    def _guarded_target(self, name: str) -> Path:
        folder = Path(self.folder().path)
        if not folder.is_absolute():
            raise PathNotAllowedError("export folder must be absolute")
        target = PathGuard([folder]).check(folder / name)  # symlinks resolved: no escape
        if target.parent != folder.resolve():
            raise PathNotAllowedError("export target outside the export folder")
        return target

    # ------------------------------------------------------------------ start
    def start(self, workspace_id: str, req: ExportRequest) -> ExportStarted:
        if self._workspaces.get(workspace_id).status is WorkspaceStatus.ARCHIVED:
            raise WorkspaceArchivedError("workspace is archived", {"workspaceId": workspace_id})
        self._workspaces.open(workspace_id)
        file = self._files_repo.get_file(workspace_id, req.file_id)
        if file.status not in READY:
            raise FileNotEditableError("file is not ready", {"fileId": file.id, "reason": file.status.value})
        if file.pending_changes > 0:
            raise UnsavedChangesError(
                "save the file before exporting", {"fileId": file.id, "pendingChanges": file.pending_changes}
            )
        src = self._exports.source(workspace_id, req.file_id)
        if file.format is FileFormat.XLS:
            expected, export_type = ExportFormat.XLSX, ExportType.XLS_CONVERTED
        else:
            expected, export_type = ExportFormat(file.format.value), ExportType.CORRECTED_WORKBOOK
        if req.format != expected.value:
            raise ValidationFailedError(
                "export format must be the file's own format",
                {"reason": "format_not_allowed", "expected": expected.value, "fileId": file.id},
            )
        name = export_file_name(req.file_name, src.display_name, src.version_no, expected.value)
        target_path: str | None = None
        if req.target is ExportTarget.EXPORT_FOLDER:
            target = self._guarded_target(name)
            if target.is_dir():
                raise ExportTargetError(
                    "a folder has this name", {"reason": "target_is_folder", "fileName": name}
                )
            if target.exists() and not req.overwrite:
                raise ConfirmationRequiredError(
                    "a file with this name exists in the export folder",
                    {"reason": "target_exists", "fileName": name},
                )
            target_path = str(target)
        export_id = self._new_id()
        created = self._exports.create(
            workspace_id,
            ExportJob(
                id=export_id,
                file_id=file.id,
                export_type=export_type,
                format=expected,
                source_version_id=src.version_id,
                source_version_no=src.version_no,
                target=req.target,
                file_name=name,
                status=ExportStatus.QUEUED,
                created_at=self._now(),
                target_path=target_path,
            ),
            {"overwrite": req.overwrite, "requestedName": req.file_name, "expectedSha256": src.sha256},
        )
        overwrite = req.overwrite

        def run(ctx: JobContext) -> dict[str, Any]:
            return self.run(workspace_id, export_id, ctx, overwrite=overwrite)

        job = self._jobs.submit(workspace_id, EXPORT_JOB_KIND, run, cancellable=False)
        self._exports.set_job(workspace_id, export_id, job.id)
        return ExportStarted(export=created, job=job)

    # ------------------------------------------------------------------ job
    def run(self, workspace_id: str, export_id: str, ctx: JobContext, *, overwrite: bool) -> dict[str, Any]:
        job = self._exports.get(workspace_id, export_id)
        staged_rel: str | None = None
        try:
            self._exports.set_status(workspace_id, export_id, ExportStatus.RUNNING)
            src = self._exports.source(workspace_id, job.file_id)
            if src.version_id != job.source_version_id:
                raise ExportSourceChangedError(
                    "the file was saved again after the export was requested", {"fileId": job.file_id}
                )
            fmt = job.format.value
            staged_rel, staged = self._out.staging_path(workspace_id, export_id, fmt)
            ctx.report(0.1, "export.copying")
            self._exports.set_status(workspace_id, export_id, ExportStatus.VERIFYING)
            source_path = self._files.path(workspace_id, src.relpath)
            if job.export_type is ExportType.XLS_CONVERTED:
                artifact = self._writer.convert_xls_verified(source_path, staged)
            else:
                manifest = (
                    self._files.read_manifest(workspace_id, src.manifest_relpath)
                    if src.manifest_relpath and fmt != ExportFormat.CSV.value
                    else None
                )
                artifact = self._writer.copy_verified(source_path, staged, fmt, src.sha256, manifest)
            self._fault("export_after_verify")
            ctx.report(0.7, "export.publishing")
            if job.target is ExportTarget.DOWNLOAD:
                stored = self._out.store_download(workspace_id, staged_rel, export_id, fmt)
                staged_rel = None
                done = self._exports.complete(
                    workspace_id,
                    export_id,
                    artifact,
                    stored_relpath=stored,
                    target_path=None,
                    overwritten=False,
                )
            else:
                target = self._guarded_target(job.file_name)
                if job.target_path is not None and str(target) != job.target_path:
                    raise PathNotAllowedError("the export folder changed after the export was requested")
                self._out.prepare_folder(target.parent)
                temp = self._out.temp_for(target)
                self._exports.set_status(
                    workspace_id, export_id, ExportStatus.VERIFYING, temp_relpath=str(temp)
                )
                self._fault("export_before_publish")
                replaced = self._out.publish(staged, target, artifact.sha256, overwrite=overwrite, temp=temp)
                done = self._exports.complete(
                    workspace_id,
                    export_id,
                    artifact,
                    stored_relpath=None,
                    target_path=str(target),
                    overwritten=replaced,
                )
        except BaseException as exc:
            mapped = _map_error(exc, job.file_name)
            if staged_rel is not None:
                self._out.delete(workspace_id, staged_rel)
                staged_rel = None
            if mapped is not None:
                with contextlib.suppress(DomainError):
                    self._exports.fail(workspace_id, export_id, error_dict(mapped))
                if mapped is not exc:
                    raise mapped from exc
            raise
        finally:
            if staged_rel is not None:
                self._out.delete(workspace_id, staged_rel)
        self._prune(workspace_id)
        ctx.report(1.0, "export.done")
        return {
            "exportId": done.id,
            "status": done.status.value,
            "sha256": done.sha256,
            "fileName": done.file_name,
        }

    def _prune(self, workspace_id: str) -> None:
        for export_id, relpath in self._exports.stale_downloads(workspace_id, KEEP_DOWNLOADS):
            self._out.delete(workspace_id, relpath)
            self._exports.mark_purged(workspace_id, export_id)

    # ------------------------------------------------------------------ queries
    def get(self, workspace_id: str, export_id: str) -> ExportJob:
        return self._exports.get(workspace_id, export_id)

    def list_exports(self, workspace_id: str, file_id: str | None, limit: int = 50) -> list[ExportJob]:
        self._workspaces.get(workspace_id)
        return self._exports.list_jobs(workspace_id, file_id, limit)

    def download(self, workspace_id: str, export_id: str) -> DownloadFile:
        job = self._exports.get(workspace_id, export_id)
        if not job.downloadable or job.stored_relpath is None:
            raise ExportNotReadyError(
                "export is not available for download", {"exportId": export_id, "status": job.status.value}
            )
        path = self._out.download_path(workspace_id, job.stored_relpath)
        if not path.is_file():
            raise ExportNotReadyError(
                "export file was cleaned up", {"exportId": export_id, "status": "purged"}
            )
        return DownloadFile(path=path, file_name=job.file_name, media_type=MEDIA_TYPES[job.format.value])


def _map_error(exc: BaseException, file_name: str) -> DomainError | None:
    """Errors recorded on the export row (``None``: not an error to record, e.g. interpreter exit)."""
    if isinstance(exc, DomainError) and not isinstance(exc, VerificationFailedError):
        return exc
    if isinstance(exc, VerificationFailedError):
        return ExportVerificationFailedError("export verification failed", exc.params)
    if isinstance(exc, FileExistsError):
        return ConfirmationRequiredError(
            "a file with this name exists in the export folder",
            {"reason": "target_exists", "fileName": file_name},
        )
    if isinstance(exc, OSError):
        reason = "disk_full" if exc.errno == errno.ENOSPC else "io_error"
        return ExportTargetError("the export could not be written", {"reason": reason})
    if isinstance(exc, Exception):
        return ExportVerificationFailedError(
            "export failed", {"check": "unexpected", "error": type(exc).__name__}
        )
    return None
