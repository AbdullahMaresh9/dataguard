"""Exports and the export-folder setting (API_CONTRACTS.md §12, SRS FR-12)."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import FileResponse

from app.api.deps import ContainerDep
from app.api.routes.files import FilesDep
from app.api.schemas.exports import (
    CreateExportRequest,
    ExportAccepted,
    ExportDto,
    ExportFolderDto,
    ExportList,
    UpdateExportFolderRequest,
)
from app.application.use_cases.exports import ExportRequest, ExportService
from app.core.config import API_VERSION
from app.domain.entities.export import ExportTarget

router = APIRouter(tags=["exports"])
_PREFIX = f"/api/{API_VERSION}"


def get_exports(container: ContainerDep) -> ExportService:
    return container.exports


ExportsDep = Annotated[ExportService, Depends(get_exports)]


def content_disposition(file_name: str) -> str:
    """``attachment`` with an ASCII fallback and the exact UTF-8 name (RFC 6266 / RFC 5987)."""
    fallback = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\%' else "_" for ch in file_name)
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(file_name, safe='')}"


@router.post(
    "/exports",
    response_model=ExportAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="createExport",
    responses={
        409: {"description": "UNSAVED_CHANGES, CONFIRMATION_REQUIRED (target exists), FILE_NOT_EDITABLE"},
        403: {"description": "PATH_NOT_ALLOWED"},
    },
)
def create_export(
    body: CreateExportRequest, exports: ExportsDep, svc: FilesDep, response: Response
) -> ExportAccepted:
    ws = svc.locate("file", body.file_id)
    started = exports.start(
        ws,
        ExportRequest(
            file_id=body.file_id,
            format=body.format,
            target=ExportTarget(body.target.mode),
            file_name=body.file_name,
            overwrite=body.overwrite,
        ),
    )
    response.headers["Location"] = f"{_PREFIX}/exports/{started.export.id}"
    return ExportAccepted(export_id=started.export.id, job_id=started.job.id)


@router.get("/exports", response_model=ExportList, operation_id="listExports")
def list_exports(
    exports: ExportsDep,
    workspace_id: Annotated[str, Query(alias="workspaceId", max_length=64)],
    file_id: Annotated[str | None, Query(alias="fileId", max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ExportList:
    return ExportList(items=[ExportDto.of(e) for e in exports.list_exports(workspace_id, file_id, limit)])


@router.get("/exports/{export_id}", response_model=ExportDto, operation_id="getExport")
def get_export(export_id: str, exports: ExportsDep, svc: FilesDep) -> ExportDto:
    ws = svc.locate("export", export_id)
    return ExportDto.of(exports.get(ws, export_id))


@router.get(
    "/exports/{export_id}/download",
    operation_id="downloadExport",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}}, 409: {"description": "EXPORT_NOT_READY"}},
)
def download_export(export_id: str, exports: ExportsDep, svc: FilesDep) -> FileResponse:
    ws = svc.locate("export", export_id)
    file = exports.download(ws, export_id)
    return FileResponse(
        file.path,
        media_type=file.media_type,
        headers={"Content-Disposition": content_disposition(file.file_name), "Cache-Control": "no-store"},
    )


@router.get(
    "/settings/export-folder",
    response_model=ExportFolderDto,
    operation_id="getExportFolder",
    tags=["settings"],
)
def get_export_folder(exports: ExportsDep) -> ExportFolderDto:
    return ExportFolderDto.of(exports.folder())


@router.put(
    "/settings/export-folder",
    response_model=ExportFolderDto,
    operation_id="setExportFolder",
    tags=["settings"],
    responses={403: {"description": "PATH_NOT_ALLOWED"}, 422: {"description": "EXPORT_TARGET_INVALID"}},
)
def set_export_folder(body: UpdateExportFolderRequest, exports: ExportsDep) -> ExportFolderDto:
    return ExportFolderDto.of(exports.set_folder(body.path))
