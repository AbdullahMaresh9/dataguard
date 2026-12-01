"""Grid editor routes: views, locate, search, undo/redo, restore-original (API_CONTRACTS.md §6, §11).

Deviation from the contract table (documented there): view rows are read from
``/worksheets/{id}/views/{viewId}/rows?start=&end=`` (0-based positions, end exclusive) instead of
overloading ``/rows`` (which keeps Excel row numbers for the inspector).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import ContainerDep, IfMatchDep, etag
from app.api.routes.files import FilesDep, SavesDep
from app.api.schemas.editing import (
    HistoryDto,
    HistoryStepDto,
    HistoryStepRequest,
    LocateDto,
    RestorePreviewDto,
    RestoreRequest,
    SearchPageDto,
    SearchRequest,
    ViewDto,
    ViewRequest,
    ViewRowBlockDto,
    ViewRowDto,
)
from app.api.schemas.files import SaveAccepted
from app.application.use_cases.editing import GridService, HistoryService
from app.core.config import API_VERSION

router = APIRouter(tags=["grid"])
_PREFIX = f"/api/{API_VERSION}"


def get_grid(container: ContainerDep) -> GridService:
    return container.grid


def get_history(container: ContainerDep) -> HistoryService:
    return container.history


GridDep = Annotated[GridService, Depends(get_grid)]
HistoryDep = Annotated[HistoryService, Depends(get_history)]


@router.post("/worksheets/{worksheet_id}/views", response_model=ViewDto, operation_id="createView")
def create_view(worksheet_id: str, body: ViewRequest, grid: GridDep, svc: FilesDep) -> ViewDto:
    ws = svc.locate("worksheet", worksheet_id)
    return ViewDto.of(grid.create_view(ws, worksheet_id, body.to_domain()))


@router.get(
    "/worksheets/{worksheet_id}/views/{view_id}/rows",
    response_model=ViewRowBlockDto,
    response_model_exclude_none=True,
    operation_id="getViewRows",
)
def get_view_rows(
    worksheet_id: str,
    view_id: str,
    grid: GridDep,
    svc: FilesDep,
    start: Annotated[int, Query(ge=0, le=1_048_576)] = 0,
    end: Annotated[int, Query(ge=1, le=1_048_577)] = 100,
) -> ViewRowBlockDto:
    ws = svc.locate("worksheet", worksheet_id)
    sheet = svc.worksheet(ws, worksheet_id).worksheet
    stale = svc.formulas_stale(ws, sheet.file_id)
    block = grid.view_rows(ws, worksheet_id, view_id, start, end)
    return ViewRowBlockDto(
        view_id=view_id,
        worksheet_id=worksheet_id,
        start=block.start,
        end=block.end,
        row_count=block.view.row_count,
        rows=[ViewRowDto.of_view(r, stale) for r in block.rows],
    )


@router.get(
    "/worksheets/{worksheet_id}/locate",
    response_model=LocateDto,
    response_model_exclude_none=True,
    operation_id="locateCell",
)
def locate_cell(
    worksheet_id: str,
    grid: GridDep,
    svc: FilesDep,
    ref: Annotated[str, Query(min_length=2, max_length=12)],
    view_id: Annotated[str | None, Query(alias="viewId", max_length=64)] = None,
) -> LocateDto:
    ws = svc.locate("worksheet", worksheet_id)
    return LocateDto.of(grid.locate(ws, worksheet_id, ref, view_id))


@router.post(
    "/worksheets/{worksheet_id}/search",
    response_model=SearchPageDto,
    response_model_exclude_none=True,
    operation_id="searchWorksheet",
)
def search_worksheet(worksheet_id: str, body: SearchRequest, grid: GridDep, svc: FilesDep) -> SearchPageDto:
    ws = svc.locate("worksheet", worksheet_id)
    return SearchPageDto.of(grid.search(ws, worksheet_id, body.q, body.after_row, body.limit))


@router.get(
    "/workspaces/{workspace_id}/history",
    response_model=HistoryDto,
    operation_id="getHistory",
    tags=["history"],
)
def get_history_state(workspace_id: str, history: HistoryDep, response: Response) -> HistoryDto:
    state = history.history(workspace_id)
    response.headers.update(etag(state.revision))
    return HistoryDto.of(state)


_STEP_RESPONSES: dict[int | str, dict[str, str]] = {
    409: {
        "description": "Nothing to undo/redo, a save of the file is running, or the value cannot be restored"
    },
    412: {"description": "If-Match does not match"},
    428: {"description": "If-Match missing"},
}


@router.post(
    "/transactions/undo",
    response_model=HistoryStepDto,
    response_model_exclude_none=True,
    operation_id="undo",
    tags=["history"],
    responses=_STEP_RESPONSES,
)
def undo(
    body: HistoryStepRequest, history: HistoryDep, revision: IfMatchDep, response: Response
) -> HistoryStepDto:
    result = history.undo(body.workspace_id, revision)
    response.headers.update(etag(result.revision))
    return HistoryStepDto.of(result)


@router.post(
    "/transactions/redo",
    response_model=HistoryStepDto,
    response_model_exclude_none=True,
    operation_id="redo",
    tags=["history"],
    responses=_STEP_RESPONSES,
)
def redo(
    body: HistoryStepRequest, history: HistoryDep, revision: IfMatchDep, response: Response
) -> HistoryStepDto:
    result = history.redo(body.workspace_id, revision)
    response.headers.update(etag(result.revision))
    return HistoryStepDto.of(result)


@router.get(
    "/files/{file_id}/restore-original",
    response_model=RestorePreviewDto,
    operation_id="previewRestoreOriginal",
    tags=["save"],
)
def preview_restore(file_id: str, saves: SavesDep, svc: FilesDep) -> RestorePreviewDto:
    ws = svc.locate("file", file_id)
    p = saves.restore_preview(ws, file_id)
    return RestorePreviewDto(
        edited_cells=p["editedCells"], pending_changes=p["pendingChanges"], version_no=p["versionNo"]
    )


@router.post(
    "/files/{file_id}/restore-original",
    response_model=SaveAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="restoreOriginal",
    tags=["save"],
    responses={
        409: {"description": "Confirmation required (params: editedCells, pendingChanges) or save running"},
        412: {"description": "If-Match does not match"},
        428: {"description": "If-Match missing"},
    },
)
def restore_original(
    file_id: str,
    body: RestoreRequest,
    saves: SavesDep,
    svc: FilesDep,
    revision: IfMatchDep,
    response: Response,
) -> SaveAccepted:
    ws = svc.locate("file", file_id)
    started = saves.restore_original(ws, file_id, body.confirm, revision, body.reason)
    response.headers["Location"] = f"{_PREFIX}/saves/{started.save_id}"
    return SaveAccepted(job_id=started.job.id, save_id=started.save_id)
