"""Reconciliation sessions (API_CONTRACTS.md §11, FR-08)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import ContainerDep
from app.api.routes.files import FilesDep
from app.api.schemas.reconciliation import (
    CategoryDto,
    ItemStatusDto,
    ItemStatusRequest,
    ReconciliationSessionDto,
    ReconItemDto,
    ReconItemPage,
    ReconItemViewDto,
)
from app.application.use_cases.reconciliation import ReconciliationService
from app.domain.entities.reconciliation import ItemFilter, ItemStatus
from app.domain.errors import NotFoundError
from app.domain.interfaces.ports import PageRequest
from app.domain.rules.reconcile import Category

router = APIRouter()


def get_reconciliation(container: ContainerDep) -> ReconciliationService:
    return container.reconciliation


ReconDep = Annotated[ReconciliationService, Depends(get_reconciliation)]
Limit = Annotated[int, Query(ge=1, le=200)]


@router.post(
    "/matching/runs/{run_id}/reconciliation",
    response_model=ReconciliationSessionDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createReconciliation",
    tags=["reconciliation"],
)
def create_session(run_id: str, r: ReconDep, svc: FilesDep, response: Response) -> ReconciliationSessionDto:
    """Builds (once) the reconciliation of a completed two-sheet matching run."""
    ws = svc.locate("matching_run", run_id)
    svc.open_workspace(ws, write=True)
    existed = r.session_for_run(ws, run_id) is not None
    session = r.create_session(ws, run_id)
    if existed:
        response.status_code = status.HTTP_200_OK
    return ReconciliationSessionDto.of(session)


@router.get(
    "/matching/runs/{run_id}/reconciliation",
    response_model=ReconciliationSessionDto,
    operation_id="getRunReconciliation",
    tags=["reconciliation"],
)
def get_run_session(run_id: str, r: ReconDep, svc: FilesDep) -> ReconciliationSessionDto:
    ws = svc.locate("matching_run", run_id)
    svc.open_workspace(ws)
    session = r.session_for_run(ws, run_id)
    if session is None:
        raise NotFoundError("no reconciliation for this run yet", {"runId": run_id})
    return ReconciliationSessionDto.of(session)


@router.get(
    "/reconciliation/{session_id}",
    response_model=ReconciliationSessionDto,
    operation_id="getReconciliation",
    tags=["reconciliation"],
)
def get_session(session_id: str, r: ReconDep, svc: FilesDep) -> ReconciliationSessionDto:
    ws = svc.locate("reconciliation_session", session_id)
    svc.open_workspace(ws)
    return ReconciliationSessionDto.of(r.get_session(ws, session_id))


@router.get(
    "/reconciliation/{session_id}/items",
    response_model=ReconItemPage,
    operation_id="listReconciliationItems",
    tags=["reconciliation"],
)
def list_items(
    session_id: str,
    r: ReconDep,
    svc: FilesDep,
    category: Annotated[CategoryDto | None, Query()] = None,
    status_: Annotated[ItemStatusDto | None, Query(alias="status")] = None,
    cursor: Annotated[str | None, Query(max_length=32)] = None,
    limit: Limit = 50,
) -> ReconItemPage:
    ws = svc.locate("reconciliation_session", session_id)
    svc.open_workspace(ws)
    f = ItemFilter(Category(category) if category else None, ItemStatus(status_) if status_ else None)
    page = r.items(ws, session_id, f, PageRequest(cursor=cursor, limit=limit))
    return ReconItemPage(items=[ReconItemViewDto.of(v) for v in page.items], next_cursor=page.next_cursor)


@router.post(
    "/reconciliation/items/{item_id}/status",
    response_model=ReconItemDto,
    operation_id="setReconciliationItemStatus",
    tags=["reconciliation"],
)
def set_item_status(item_id: str, body: ItemStatusRequest, r: ReconDep, svc: FilesDep) -> ReconItemDto:
    """Leave an item unchanged on purpose (``skipped``, BR-08) or reopen it."""
    ws = svc.locate("reconciliation_item", item_id)
    svc.open_workspace(ws, write=True)
    return ReconItemDto.of(r.set_item_status(ws, item_id, ItemStatus(body.status), body.reason))
