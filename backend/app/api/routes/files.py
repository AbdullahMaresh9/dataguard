"""Files, workbooks, worksheets, cell operations and saves (API_CONTRACTS.md §5, §6, §10, §11).

Uploads are multipart only (ADR-035): the browser never sends a path. Routes addressed by an id
alone (``/files/{id}``) find the owning workspace among the opened ones.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, BinaryIO

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile, status

from app.api.deps import ContainerDep, IfMatchDep, PageDep, etag
from app.api.schemas.files import (
    CellDetailDto,
    FileStatusDto,
    HeaderRequest,
    ImportHistoryEntryDto,
    ManifestSummaryDto,
    OperationDto,
    OperationRequest,
    RemoveFileRequest,
    RiskAssessmentDto,
    RowBlockDto,
    RowDto,
    SaveAccepted,
    SaveStatusDto,
    SourceFileDto,
    SourceFilePage,
    UploadAccepted,
    WorksheetDetailDto,
    WorksheetDto,
)
from app.api.schemas.workspaces import JobAccepted
from app.application.use_cases.files import FileService, UploadItem
from app.application.use_cases.operations import CellSetItem, CellSetRequest, OperationService
from app.application.use_cases.save import SaveService
from app.core.config import API_VERSION
from app.domain.entities.files import FileStatus
from app.domain.errors import FileTooLargeError, ValidationFailedError

router = APIRouter(tags=["files"])
_PREFIX = f"/api/{API_VERSION}"
MAX_FILES_PER_REQUEST = 20
CHUNK = 1024 * 1024


def get_files(container: ContainerDep) -> FileService:
    return container.files


def get_operations(container: ContainerDep) -> OperationService:
    return container.operations


def get_saves(container: ContainerDep) -> SaveService:
    return container.saves


FilesDep = Annotated[FileService, Depends(get_files)]
OpsDep = Annotated[OperationService, Depends(get_operations)]
SavesDep = Annotated[SaveService, Depends(get_saves)]


def _revision_header(svc: FileService, workspace_id: str, response: Response) -> None:
    rev = svc.workspace_revision(workspace_id)
    response.headers.update(etag(rev))


def _chunks(fh: BinaryIO) -> Iterator[bytes]:
    while chunk := fh.read(CHUNK):
        yield chunk


# ------------------------------------------------------------------ files
@router.post(
    "/workspaces/{workspace_id}/files",
    response_model=UploadAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="uploadFiles",
    responses={413: {"description": "File too large"}, 415: {"description": "Unsupported format"}},
)
def upload_files(
    workspace_id: str,
    request: Request,
    files: Annotated[list[UploadFile], File(description="One or more workbooks (xlsx, xlsm, csv, xls)")],
    svc: FilesDep,
    container: ContainerDep,
    response: Response,
) -> UploadAccepted:
    if len(files) > MAX_FILES_PER_REQUEST:
        raise ValidationFailedError("too many files in one request", {"max": MAX_FILES_PER_REQUEST})
    limit = container.settings.max_upload_mb * 1024 * 1024
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit * len(files) + 1024 * 1024:
        raise FileTooLargeError("request exceeds the configured limit", {"maxBytes": limit})
    items = [UploadItem(filename=f.filename or "upload", chunks=_chunks(f.file)) for f in files]
    try:
        result = svc.upload(workspace_id, items)
    finally:
        for f in files:
            f.file.close()
    if result.job is not None:
        response.headers["Location"] = f"{_PREFIX}/jobs/{result.job.id}"
    _revision_header(svc, workspace_id, response)
    return UploadAccepted.build(
        list(result.files), list(result.rejected), result.job.id if result.job else None
    )


@router.get("/workspaces/{workspace_id}/files", response_model=SourceFilePage, operation_id="listFiles")
def list_files(
    workspace_id: str,
    svc: FilesDep,
    page: PageDep,
    response: Response,
    status_filter: Annotated[FileStatusDto | None, Query(alias="status")] = None,
) -> SourceFilePage:
    result = svc.list_files(workspace_id, FileStatus(status_filter) if status_filter else None, page)
    _revision_header(svc, workspace_id, response)
    return SourceFilePage(items=[SourceFileDto.of(f) for f in result.items], next_cursor=result.next_cursor)


@router.get("/files/{file_id}", response_model=SourceFileDto, operation_id="getFile")
def get_file(file_id: str, svc: FilesDep, response: Response) -> SourceFileDto:
    ws = svc.locate("file", file_id)
    _revision_header(svc, ws, response)
    return SourceFileDto.of(svc.get(ws, file_id))


@router.delete(
    "/files/{file_id}",
    response_model=SourceFileDto,
    operation_id="removeFile",
    responses={412: {"description": "If-Match does not match"}, 428: {"description": "If-Match missing"}},
)
def remove_file(
    file_id: str, body: RemoveFileRequest, svc: FilesDep, revision: IfMatchDep, response: Response
) -> SourceFileDto:
    ws = svc.locate("file", file_id)
    removed = svc.remove(ws, file_id, body.confirm, revision)
    _revision_header(svc, ws, response)
    return SourceFileDto.of(removed)


@router.get(
    "/files/{file_id}/history", response_model=list[ImportHistoryEntryDto], operation_id="getFileHistory"
)
def file_history(file_id: str, svc: FilesDep) -> list[ImportHistoryEntryDto]:
    ws = svc.locate("file", file_id)
    return [ImportHistoryEntryDto.model_validate(h) for h in svc.history(ws, file_id)]


# ------------------------------------------------------------------ workbooks / worksheets
@router.get("/workbooks/{file_id}/manifest", response_model=ManifestSummaryDto, operation_id="getManifest")
def get_manifest(file_id: str, svc: FilesDep) -> ManifestSummaryDto:
    ws = svc.locate("file", file_id)
    return ManifestSummaryDto.of(svc.manifest(ws, file_id))


@router.get("/workbooks/{file_id}/risk", response_model=RiskAssessmentDto, operation_id="getRisk")
def get_risk(file_id: str, svc: FilesDep) -> RiskAssessmentDto:
    ws = svc.locate("file", file_id)
    return RiskAssessmentDto.of(svc.risk(ws, file_id))


@router.get(
    "/workbooks/{file_id}/worksheets", response_model=list[WorksheetDto], operation_id="listWorksheets"
)
def list_worksheets(file_id: str, svc: FilesDep) -> list[WorksheetDto]:
    ws = svc.locate("file", file_id)
    return [WorksheetDto.of(w) for w in svc.worksheets(ws, file_id)]


@router.get("/worksheets/{worksheet_id}", response_model=WorksheetDetailDto, operation_id="getWorksheet")
def get_worksheet(worksheet_id: str, svc: FilesDep, response: Response) -> WorksheetDetailDto:
    ws = svc.locate("worksheet", worksheet_id)
    _revision_header(svc, ws, response)
    return WorksheetDetailDto.of(svc.worksheet(ws, worksheet_id))


@router.put(
    "/worksheets/{worksheet_id}/header",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="setWorksheetHeader",
    responses={412: {"description": "If-Match does not match"}, 428: {"description": "If-Match missing"}},
)
def set_header(
    worksheet_id: str, body: HeaderRequest, svc: FilesDep, revision: IfMatchDep, response: Response
) -> JobAccepted:
    ws = svc.locate("worksheet", worksheet_id)
    job = svc.set_header(ws, worksheet_id, body.header_row, revision)
    response.headers["Location"] = f"{_PREFIX}/jobs/{job.id}"
    return JobAccepted(job_id=job.id)


@router.get(
    "/worksheets/{worksheet_id}/rows",
    response_model=RowBlockDto,
    response_model_exclude_none=True,
    operation_id="getRows",
)
def get_rows(
    worksheet_id: str,
    svc: FilesDep,
    start_row: Annotated[int, Query(alias="startRow", ge=1, le=1_048_576)] = 1,
    end_row: Annotated[int, Query(alias="endRow", ge=1, le=1_048_576)] = 200,
) -> RowBlockDto:
    ws = svc.locate("worksheet", worksheet_id)
    detail = svc.worksheet(ws, worksheet_id)
    stale = svc.formulas_stale(ws, detail.worksheet.file_id)
    rows = svc.rows(ws, worksheet_id, start_row, end_row)
    return RowBlockDto(
        worksheet_id=worksheet_id,
        start_row=start_row,
        end_row=end_row,
        rows=[RowDto.of(r, stale) for r in rows],
    )


@router.get(
    "/worksheets/{worksheet_id}/cells/{ref}",
    response_model=CellDetailDto,
    response_model_exclude_none=True,
    operation_id="getCell",
)
def get_cell(worksheet_id: str, ref: str, svc: FilesDep) -> CellDetailDto:
    ws = svc.locate("worksheet", worksheet_id)
    cell = svc.cell(ws, worksheet_id, ref)
    detail = svc.worksheet(ws, worksheet_id)
    return CellDetailDto.of(cell, svc.formulas_stale(ws, detail.worksheet.file_id))


# ------------------------------------------------------------------ operations
@router.post(
    "/operations",
    response_model=OperationDto,
    operation_id="createOperation",
    tags=["operations"],
    responses={
        409: {"description": "Blocked by a preservation risk, or risks need acknowledgement"},
        412: {"description": "If-Match does not match"},
        428: {"description": "If-Match missing"},
    },
)
def create_operation(
    body: OperationRequest, ops: OpsDep, svc: FilesDep, revision: IfMatchDep, response: Response
) -> OperationDto:
    req = CellSetRequest(
        items=tuple(CellSetItem(i.record_uid, i.col, i.new_value.to_domain()) for i in body.items),
        reason=body.reason,
        acknowledged=tuple(body.acknowledged_risks),
    )
    op = ops.cell_set(body.workspace_id, req, revision)
    response.headers.update(etag(op.revision))
    return OperationDto.of(op)


@router.get(
    "/operations/{operation_id}",
    response_model=OperationDto,
    operation_id="getOperation",
    tags=["operations"],
)
def get_operation(operation_id: str, ops: OpsDep, svc: FilesDep) -> OperationDto:
    ws = svc.locate("operation", operation_id)
    return OperationDto.of(ops.get(ws, operation_id))


# ------------------------------------------------------------------ save
@router.post(
    "/files/{file_id}/save",
    response_model=SaveAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="saveFile",
    tags=["save"],
)
def save_file(file_id: str, saves: SavesDep, svc: FilesDep, response: Response) -> SaveAccepted:
    ws = svc.locate("file", file_id)
    started = saves.start(ws, file_id)
    response.headers["Location"] = f"{_PREFIX}/saves/{started.save_id}"
    return SaveAccepted(job_id=started.job.id, save_id=started.save_id)


@router.get("/saves/{save_id}", response_model=SaveStatusDto, operation_id="getSave", tags=["save"])
def get_save(save_id: str, saves: SavesDep) -> SaveStatusDto:
    return SaveStatusDto.model_validate(saves.status(save_id))
