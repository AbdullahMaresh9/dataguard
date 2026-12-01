"""File import, inspection and worksheet reads (FR-01, EXCEL_PRESERVATION.md §3, ADR-035).

Import pipeline per uploaded file:

1. stream to ``staging/`` (size limit) → content probe + container safety (UnsupportedFormat /
   UnsafeArchive / Corrupt are refused here, before anything is recorded);
2. move to the read-only vault, register ``source_files`` (duplicates by sha256 are reported, not
   re-imported);
3. one background job analyses the new files: stream every row once into ``records`` (batches of
   ``RECORD_BATCH``), detect the header, compute column stats, copy the vault file to
   ``versions/<file>/v0001`` and store the structural manifest.
"""

from __future__ import annotations

import posixpath
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.domain.entities.files import (
    Compatibility,
    FileFormat,
    FileStatus,
    RiskFlag,
    RiskLevel,
    SourceFile,
    Worksheet,
    WorksheetColumn,
)
from app.domain.entities.inspection import SheetInfo, SheetRow
from app.domain.entities.job import Job
from app.domain.entities.operations import RecordView
from app.domain.entities.workspace import WorkspaceStatus
from app.domain.errors import (
    ConfirmationRequiredError,
    CorruptFileError,
    DomainError,
    FileNotEditableError,
    JobCancelledError,
    PreconditionRequiredError,
    UnsafeArchiveError,
    UnsupportedFormatError,
    ValidationFailedError,
    WorkspaceArchivedError,
)
from app.domain.interfaces.files import (
    ColumnStats,
    FileRepository,
    ImportCompletion,
    NewRecord,
    NewSourceFile,
    WorkbookEngine,
    WorkspaceFiles,
)
from app.domain.interfaces.ports import JobContext, JobRunner, Page, PageRequest, WorkspaceRepository
from app.domain.rules.header import SAMPLE_ROWS, detect_header, infer_column_type
from app.domain.rules.preservation import overall_level
from app.domain.rules.search import search_text
from app.domain.value_objects.cell import CellValue, cell_to_dict, split_ref

IMPORT_JOB_KIND = "files.import"
RECORD_BATCH = 5_000
TYPE_SAMPLE = 200
MAX_ROW_BLOCK = 500
MAX_FILENAME = 255
REJECTION_ERRORS = (UnsupportedFormatError, UnsafeArchiveError, CorruptFileError)


@dataclass(frozen=True, slots=True)
class UploadItem:
    filename: str
    chunks: Iterable[bytes]


@dataclass(frozen=True, slots=True)
class UploadedFile:
    file: SourceFile
    duplicate_of: str | None = None


@dataclass(frozen=True, slots=True)
class RejectedUpload:
    filename: str
    error: DomainError


@dataclass(frozen=True, slots=True)
class UploadResult:
    files: tuple[UploadedFile, ...]
    rejected: tuple[RejectedUpload, ...]
    job: Job | None


@dataclass(frozen=True, slots=True)
class RiskFeature:
    feature: str
    level: RiskLevel
    reason_key: str
    sheet: str | None
    count: int | None
    params: dict[str, Any]


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    file_id: str
    version_id: str
    overall: str
    compatibility: Compatibility
    features: tuple[RiskFeature, ...]


@dataclass(frozen=True, slots=True)
class ManifestSummary:
    file_id: str
    version_id: str
    version_no: int
    sha256: str
    format: FileFormat
    summary: dict[str, Any]


@dataclass(frozen=True, slots=True)
class WorksheetDetail:
    worksheet: Worksheet
    columns: tuple[WorksheetColumn, ...]


@dataclass(frozen=True, slots=True)
class CellDetail:
    worksheet_id: str
    ref: str
    row: int
    col: int
    record_uid: str | None
    original: CellValue | None
    current: CellValue | None

    @property
    def edited(self) -> bool:
        a, b = self.original, self.current
        if a is None or a.is_empty:
            return not (b is None or b.is_empty)
        return b is None or not a.same_content(b)


def clean_filename(name: str) -> str:
    """Browsers send a bare name; strip any path anyway and normalise to NFC."""
    base = posixpath.basename(name.replace("\\", "/")).strip()
    base = unicodedata.normalize("NFC", "".join(ch for ch in base if ch.isprintable()))
    if not base or base in (".", ".."):
        raise ValidationFailedError("file name is empty", {"field": "filename"})
    return base[:MAX_FILENAME]


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def error_dict(exc: DomainError) -> dict[str, Any]:
    return {"code": exc.code, "messageKey": exc.message_key, "params": dict(exc.params)}


def version_relpath(file_id: str, version_no: int, fmt: FileFormat) -> str:
    return f"versions/{file_id}/v{version_no:04d}.{fmt.value}"


class _ImportSink:
    """Receives streamed rows; writes records in batches and gathers header/column facts."""

    def __init__(
        self,
        repo: FileRepository,
        workspace_id: str,
        file_id: str,
        header_overrides: dict[str, int | None],
        ctx: JobContext,
        progress: Callable[[int], None],
    ) -> None:
        self._repo = repo
        self._ws = workspace_id
        self._file = file_id
        self._overrides = header_overrides
        self._ctx = ctx
        self._progress = progress
        self._sheet_id: str | None = None
        self._index = 0
        self._batch: list[NewRecord] = []
        self._sample: list[SheetRow] = []
        self._header: int | None = None
        self._decided = False
        self._stats: dict[int, _ColumnAcc] = {}
        self._first: int | None = None
        self._last: int | None = None
        self.rows_total = 0

    # ---- RowSink
    def begin_sheet(self, sheet: SheetInfo) -> None:
        self._sheet_id = self._repo.add_worksheet(self._ws, self._file, sheet)
        self._index = sheet.index
        self._batch, self._sample, self._stats = [], [], {}
        self._header, self._decided, self._first, self._last = None, False, None, None

    def row(self, row: SheetRow) -> None:
        values = [cell_to_dict(c) if c is not None else None for c in row.cells]
        self._batch.append(
            NewRecord(
                row=row.row, values=values, row_hash=row.fingerprint, search_text=search_text(row.cells)
            )
        )
        self.rows_total += 1
        if not self._decided:
            self._sample.append(row)
            if len(self._sample) >= SAMPLE_ROWS:
                self._decide()
        else:
            self._data_row(row)
        if len(self._batch) >= RECORD_BATCH:
            self._flush()

    def end_sheet(self, sheet: SheetInfo) -> None:
        if not self._decided:
            self._decide()
        self._flush()
        assert self._sheet_id is not None
        headers = self._header_cells()
        cols = max(sheet.max_col, len(headers), *self._stats.keys())
        hidden = set(sheet.features.get("hiddenCols", []))
        columns = []
        for col in range(1, cols + 1):
            acc = self._stats.get(col, _ColumnAcc())
            header = headers[col - 1] if col - 1 < len(headers) else None
            columns.append(
                ColumnStats(
                    col_index=col,
                    header=header,
                    inferred_type=infer_column_type(acc.sample),
                    non_empty=acc.non_empty,
                    hidden=col in hidden,
                )
            )
        data_first = self._first
        self._repo.finish_worksheet(
            self._ws, self._sheet_id, sheet, self._header, data_first, self._last, columns
        )

    # ---- helpers
    def _decide(self) -> None:
        index = str(self._index)
        if index in self._overrides:
            self._header = self._overrides[index]
        else:
            self._header = detect_header([(r.row, r.cells) for r in self._sample])
        self._decided = True
        for r in self._sample:
            self._data_row(r)

    def _header_cells(self) -> list[str | None]:
        if self._header is None:
            return []
        for r in self._sample:
            if r.row == self._header:
                return [
                    " ".join(c.raw.split()) if c is not None and not c.is_empty and c.raw.strip() else None
                    for c in r.cells
                ]
        return []

    def _data_row(self, row: SheetRow) -> None:
        if self._header is not None and row.row <= self._header:
            return
        if not any(c is not None and not c.is_empty for c in row.cells):
            return
        if self._first is None:
            self._first = row.row
        self._last = row.row
        for i, c in enumerate(row.cells, start=1):
            if c is None or c.is_empty:
                continue
            acc = self._stats.setdefault(i, _ColumnAcc())
            acc.non_empty += 1
            if len(acc.sample) < TYPE_SAMPLE:
                acc.sample.append(c)

    def _flush(self) -> None:
        if self._batch and self._sheet_id is not None:
            self._ctx.raise_if_cancelled()
            self._repo.add_records(self._ws, self._sheet_id, self._batch)
            self._progress(self.rows_total)
        self._batch = []


@dataclass(slots=True)
class _ColumnAcc:
    non_empty: int = 0
    sample: list[CellValue] = field(default_factory=list)


class FileService:
    def __init__(
        self,
        workspaces: WorkspaceRepository,
        repo: FileRepository,
        files: WorkspaceFiles,
        engine: WorkbookEngine,
        jobs: JobRunner,
        new_id: Callable[[], str],
        max_upload_bytes: int,
    ) -> None:
        self._workspaces = workspaces
        self._repo = repo
        self._files = files
        self._engine = engine
        self._jobs = jobs
        self._new_id = new_id
        self._max_bytes = max_upload_bytes

    # ================================================================== upload
    def _writable(self, workspace_id: str) -> None:
        ws = self._workspaces.get(workspace_id)
        if ws.status is WorkspaceStatus.ARCHIVED:
            raise WorkspaceArchivedError("workspace is archived", {"workspaceId": workspace_id})
        self._workspaces.open(workspace_id)  # migrations + recovery before the first write

    def upload(self, workspace_id: str, items: Sequence[UploadItem]) -> UploadResult:
        if not items:
            raise ValidationFailedError("no files in the request", {"field": "files"})
        self._writable(workspace_id)
        accepted: list[UploadedFile] = []
        rejected: list[RejectedUpload] = []
        for item in items:
            name = clean_filename(item.filename)
            staged = self._files.stage_upload(workspace_id, item.chunks, self._max_bytes)
            try:
                probe = self._engine.probe(self._files.path(workspace_id, staged.relpath), _ext(name))
            except REJECTION_ERRORS as exc:
                self._files.discard_upload(workspace_id, staged)
                self._repo.record_rejection(workspace_id, name, error_dict(exc))
                rejected.append(RejectedUpload(filename=name, error=exc))
                continue
            except BaseException:
                self._files.discard_upload(workspace_id, staged)
                raise
            stored = self._files.vault_upload(workspace_id, staged, probe.format.value)
            file, duplicate = self._repo.add_file(
                workspace_id,
                NewSourceFile(
                    display_name=name,
                    original_filename=name,
                    format=probe.format,
                    sha256=stored.sha256,
                    size_bytes=stored.size,
                    vault_relpath=stored.relpath,
                ),
            )
            accepted.append(UploadedFile(file=file, duplicate_of=file.id if duplicate else None))
        if not accepted and len(rejected) == 1:
            raise rejected[0].error
        # New files, plus duplicates of a file whose analysis failed or was interrupted (retry).
        new_ids = list(
            dict.fromkeys(
                u.file.id for u in accepted if u.duplicate_of is None or u.file.status is FileStatus.FAILED
            )
        )
        job = self._submit_import(workspace_id, new_ids) if new_ids else None
        if job is not None:  # reflect "analyzing" status queued by the job
            accepted = [
                UploadedFile(file=self._repo.get_file(workspace_id, u.file.id), duplicate_of=u.duplicate_of)
                for u in accepted
            ]
        return UploadResult(files=tuple(accepted), rejected=tuple(rejected), job=job)

    def _submit_import(self, workspace_id: str, file_ids: Sequence[str]) -> Job:
        ids = tuple(file_ids)

        def run(ctx: JobContext) -> dict[str, Any]:
            done: list[str] = []
            failed: list[str] = []
            for n, fid in enumerate(ids):
                ok = self.analyze(workspace_id, fid, ctx, n, len(ids))
                (done if ok else failed).append(fid)
            return {"analyzed": done, "failed": failed}

        return self._jobs.submit(workspace_id, IMPORT_JOB_KIND, run, cancellable=True)

    # ================================================================== analysis
    def analyze(
        self, workspace_id: str, file_id: str, ctx: JobContext, position: int = 0, total: int = 1
    ) -> bool:
        file = self._repo.get_file(workspace_id, file_id)
        if file.status is FileStatus.REMOVED:
            return False
        self._repo.begin_analysis(workspace_id, file_id)
        ctx.report(position / max(total, 1), "import.analyzing")
        try:
            options = self._repo.file_options(workspace_id, file_id)
            overrides = {str(k): v for k, v in dict(options.get("headerRows", {})).items()}
            version = file.current_version
            if version is not None:
                relpath = version_relpath(file_id, version.version_no, file.format)
            else:
                relpath = self._vault_relpath(workspace_id, file)
            path = self._files.path(workspace_id, relpath)
            probe = self._engine.probe(path, file.format.value)
            est = max(1, file.size_bytes // 60)

            def progress(rows: int) -> None:
                frac = min(0.95, rows / est)
                ctx.report((position + frac) / max(total, 1), "import.readingRows")

            sink = _ImportSink(self._repo, workspace_id, file_id, overrides, ctx, progress)
            stem = file.display_name.rsplit(".", 1)[0] if "." in file.display_name else file.display_name
            result = self._engine.inspect(path, probe, sink, sheet_name=stem[:31] or "CSV")
            ctx.raise_if_cancelled()
            if version is None:
                version_id = self._new_id()
                target = version_relpath(file_id, 1, file.format)
                copied = self._files.copy_to_version(workspace_id, relpath, target)
                if copied.sha256 != file.sha256:
                    raise CorruptFileError(
                        "version copy differs from the original", {"reason": "copy_mismatch"}
                    )
                manifest_rel, manifest_sha = self._files.write_manifest(
                    workspace_id, version_id, result.manifest
                )
                completion = ImportCompletion(
                    result, target, copied.sha256, copied.size, version_id, manifest_rel, manifest_sha
                )
            else:
                completion = ImportCompletion(
                    result, relpath, version.sha256, file.size_bytes, version.id, "", ""
                )
            self._repo.complete_import(workspace_id, file_id, completion)
            ctx.report((position + 1) / max(total, 1), "import.done")
            return True
        except JobCancelledError:
            self._repo.fail_import(
                workspace_id,
                file_id,
                {"code": "IMPORT_CANCELLED", "messageKey": "errors.import.cancelled", "params": {}},
            )
            raise
        except DomainError as exc:
            self._repo.fail_import(workspace_id, file_id, error_dict(exc))
            return False

    def _vault_relpath(self, workspace_id: str, file: SourceFile) -> str:
        return f"vault/originals/{file.sha256}.{file.format.value}"

    # ================================================================== queries
    def list_files(self, workspace_id: str, status: FileStatus | None, page: PageRequest) -> Page[SourceFile]:
        self._workspaces.get(workspace_id)
        self._workspaces.open(workspace_id)
        return self._repo.list_files(workspace_id, status, page)

    def get(self, workspace_id: str, file_id: str) -> SourceFile:
        return self._repo.get_file(workspace_id, file_id)

    def history(self, workspace_id: str, file_id: str) -> list[dict[str, Any]]:
        return self._repo.history(workspace_id, file_id)

    def remove(
        self, workspace_id: str, file_id: str, confirm: bool, expected_revision: int | None
    ) -> SourceFile:
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        if not confirm:
            raise ConfirmationRequiredError("removing a file must be confirmed", {"action": "remove_file"})
        self._writable(workspace_id)
        return self._repo.remove_file(workspace_id, file_id, expected_revision)

    def manifest(self, workspace_id: str, file_id: str) -> ManifestSummary:
        file = self._repo.get_file(workspace_id, file_id)
        version, _rel, summary = self._repo.manifest_info(workspace_id, file_id)
        return ManifestSummary(file_id, version.id, version.version_no, version.sha256, file.format, summary)

    def risk(self, workspace_id: str, file_id: str) -> RiskAssessment:
        file = self._repo.get_file(workspace_id, file_id)
        version, _rel, _summary = self._repo.manifest_info(workspace_id, file_id)
        details = self._repo.risk_details(workspace_id, file_id)
        flags = [
            RiskFlag(
                code=str(d["code"]),
                level=RiskLevel(str(d["level"])),
                reason_key=str(d["reasonKey"]),
                sheet=d.get("sheet"),
                params=dict(d.get("params") or {}),
            )
            for d in details
        ]
        compat = file.compatibility or Compatibility.READ_ONLY
        features = tuple(
            RiskFeature(
                feature=f.code,
                level=f.level,
                reason_key=f.reason_key,
                sheet=f.sheet,
                count=int(f.params["count"]) if isinstance(f.params.get("count"), int) else None,
                params={k: v for k, v in f.params.items() if k != "count"},
            )
            for f in flags
        )
        return RiskAssessment(file_id, version.id, overall_level(flags, compat), compat, features)

    def worksheets(self, workspace_id: str, file_id: str) -> list[Worksheet]:
        return self._repo.worksheets(workspace_id, file_id)

    def worksheet(self, workspace_id: str, worksheet_id: str) -> WorksheetDetail:
        sheet = self._repo.worksheet(workspace_id, worksheet_id)
        return WorksheetDetail(sheet, tuple(self._repo.columns(workspace_id, worksheet_id)))

    def rows(self, workspace_id: str, worksheet_id: str, start_row: int, end_row: int) -> list[RecordView]:
        if start_row < 1 or end_row < start_row:
            raise ValidationFailedError("invalid row range", {"field": "startRow"})
        self._repo.worksheet(workspace_id, worksheet_id)
        rows = self._repo.rows(
            workspace_id, worksheet_id, start_row, min(MAX_ROW_BLOCK, end_row - start_row + 1)
        )
        return [r for r in rows if r.row <= end_row]

    def cell(self, workspace_id: str, worksheet_id: str, ref: str) -> CellDetail:
        try:
            row, col = split_ref(ref.upper())
        except ValueError as exc:
            raise ValidationFailedError("invalid cell reference", {"field": "ref"}) from exc
        self._repo.worksheet(workspace_id, worksheet_id)
        found = self._repo.rows(workspace_id, worksheet_id, row, 1)
        rec = found[0] if found and found[0].row == row else None
        if rec is None:
            return CellDetail(worksheet_id, ref.upper(), row, col, None, None, None)
        original = rec.original[col - 1] if col - 1 < len(rec.original) else None
        current = rec.current[col - 1] if col - 1 < len(rec.current) else None
        return CellDetail(worksheet_id, ref.upper(), row, col, rec.uid, original, current)

    def set_header(
        self, workspace_id: str, worksheet_id: str, header_row: int | None, expected_revision: int | None
    ) -> Job:
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        self._writable(workspace_id)
        sheet = self._repo.worksheet(workspace_id, worksheet_id)
        if header_row is not None and not (1 <= header_row <= max(sheet.max_row, 1)):
            raise ValidationFailedError("header row outside the sheet", {"field": "headerRow"})
        file = self._repo.get_file(workspace_id, sheet.file_id)
        if file.status in (FileStatus.ANALYZING, FileStatus.NEW):
            raise FileNotEditableError("file is being analysed", {"fileId": file.id, "reason": "analyzing"})
        self._repo.set_header_override(workspace_id, file.id, sheet.index, header_row, expected_revision)
        return self._submit_import(workspace_id, [file.id])

    # ================================================================== lookup for id-only routes
    def locate(self, kind: str, entity_id: str) -> str:
        return self._repo.locate(kind, entity_id)

    def open_workspace(self, workspace_id: str, *, write: bool = False) -> None:
        """Make sure the workspace exists and is migrated; ``write`` also refuses archived ones."""
        if write:
            self._writable(workspace_id)
        else:
            self._workspaces.get(workspace_id)
            self._workspaces.open(workspace_id)

    def formulas_stale(self, workspace_id: str, file_id: str) -> bool:
        """Cached formula values are stale once the file has edits (``fullCalcOnLoad`` is set)."""
        f = self._repo.get_file(workspace_id, file_id)
        return f.pending_changes > 0 or (f.current_version is not None and f.current_version.version_no > 1)

    def workspace_revision(self, workspace_id: str) -> int | None:
        return self._workspaces.get(workspace_id).revision
