"""Delete whole rows / columns: preview, apply (job), undo (API_CONTRACTS.md §6.4, Phase 8.1)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import ContainerDep, IfMatchDep
from app.api.routes.files import FilesDep
from app.api.schemas.files import SaveAccepted
from app.api.schemas.structure import (
    StructureApplyDto,
    StructureEditDto,
    StructurePreviewDto,
    StructureRequestDto,
    StructureUndoDto,
)
from app.application.use_cases.structure import StructureService
from app.core.config import API_VERSION

router = APIRouter(tags=["structure"])
_PREFIX = f"/api/{API_VERSION}"


def get_structure(container: ContainerDep) -> StructureService:
    return container.structure


StructureDep = Annotated[StructureService, Depends(get_structure)]


@router.post(
    "/files/{file_id}/structure/preview",
    response_model=StructurePreviewDto,
    operation_id="previewStructureDelete",
)
def preview_delete(
    file_id: str, body: StructureRequestDto, structure: StructureDep, svc: FilesDep
) -> StructurePreviewDto:
    ws = svc.locate("file", file_id)
    req = structure.normalise(body.worksheet_id, body.axis, body.indexes)
    return StructurePreviewDto.of(structure.preview(ws, file_id, req))


@router.post(
    "/files/{file_id}/structure/delete",
    response_model=SaveAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="applyStructureDelete",
    responses={
        409: {"description": "Confirmation required, blocked (PRESERVATION_RISK_BLOCKED) or save running"},
        412: {"description": "If-Match does not match"},
        428: {"description": "If-Match missing"},
    },
)
def apply_delete(
    file_id: str,
    body: StructureApplyDto,
    structure: StructureDep,
    svc: FilesDep,
    revision: IfMatchDep,
    response: Response,
) -> SaveAccepted:
    ws = svc.locate("file", file_id)
    req = structure.normalise(body.worksheet_id, body.axis, body.indexes)
    started = structure.apply(ws, file_id, req, body.confirm, revision)
    response.headers["Location"] = f"{_PREFIX}/saves/{started.save_id}"
    return SaveAccepted(job_id=started.job.id, save_id=started.save_id)


@router.get(
    "/files/{file_id}/structure/last",
    response_model=StructureEditDto | None,
    operation_id="getLastStructureEdit",
)
def last_edit(file_id: str, structure: StructureDep, svc: FilesDep) -> StructureEditDto | None:
    ws = svc.locate("file", file_id)
    edit = structure.last_edit(ws, file_id)
    return StructureEditDto.of(edit) if edit else None


@router.post(
    "/files/{file_id}/structure/undo",
    response_model=SaveAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="undoStructureDelete",
    responses={409: {"description": "Not the latest change (UNDO_NOT_POSSIBLE) or save running"}},
)
def undo_delete(
    file_id: str,
    body: StructureUndoDto,
    structure: StructureDep,
    svc: FilesDep,
    revision: IfMatchDep,
    response: Response,
) -> SaveAccepted:
    ws = svc.locate("file", file_id)
    started = structure.undo(ws, file_id, body.edit_id, revision)
    response.headers["Location"] = f"{_PREFIX}/saves/{started.save_id}"
    return SaveAccepted(job_id=started.job.id, save_id=started.save_id)
