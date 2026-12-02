"""Workspaces, jobs and audit endpoints (API_CONTRACTS.md §5, §12)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import IfMatchDep, PageDep, WorkspacesDep, etag
from app.api.schemas.workspaces import (
    AuditEntryDto,
    AuditEventTypes,
    AuditPage,
    AuditVerifyRequest,
    AuditVerifyResponse,
    CreateWorkspaceRequest,
    JobAccepted,
    JobDto,
    OpenWorkspaceResponse,
    RecoveryReportDto,
    UpdateWorkspaceRequest,
    WorkspaceDto,
    WorkspacePage,
    WorkspaceStatusDto,
)
from app.application.use_cases.workspaces import WorkspaceChanges
from app.core.config import API_VERSION
from app.domain.entities.workspace import WorkspaceStatus
from app.domain.rules.audit_filter import build_filter

router = APIRouter(tags=["workspaces"])
_PREFIX = f"/api/{API_VERSION}"


@router.get("/workspaces", response_model=WorkspacePage, operation_id="listWorkspaces")
def list_workspaces(
    svc: WorkspacesDep,
    page: PageDep,
    status_filter: Annotated[WorkspaceStatusDto | None, Query(alias="status")] = None,
) -> WorkspacePage:
    result = svc.list(WorkspaceStatus(status_filter) if status_filter else None, page)
    return WorkspacePage(items=[WorkspaceDto.of(w) for w in result.items], next_cursor=result.next_cursor)


@router.post(
    "/workspaces",
    response_model=WorkspaceDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createWorkspace",
)
def create_workspace(body: CreateWorkspaceRequest, svc: WorkspacesDep, response: Response) -> WorkspaceDto:
    ws = svc.create(body.name)
    response.headers.update(etag(ws.revision))
    response.headers["Location"] = f"{_PREFIX}/workspaces/{ws.id}"
    return WorkspaceDto.of(ws)


@router.get("/workspaces/{workspace_id}", response_model=WorkspaceDto, operation_id="getWorkspace")
def get_workspace(workspace_id: str, svc: WorkspacesDep, response: Response) -> WorkspaceDto:
    ws = svc.get(workspace_id)
    response.headers.update(etag(ws.revision))
    return WorkspaceDto.of(ws)


@router.patch(
    "/workspaces/{workspace_id}",
    response_model=WorkspaceDto,
    operation_id="updateWorkspace",
    responses={412: {"description": "If-Match does not match"}, 428: {"description": "If-Match missing"}},
)
def update_workspace(
    workspace_id: str,
    body: UpdateWorkspaceRequest,
    svc: WorkspacesDep,
    revision: IfMatchDep,
    response: Response,
) -> WorkspaceDto:
    ws = svc.update(workspace_id, WorkspaceChanges(name=body.name, archived=body.archived), revision)
    response.headers.update(etag(ws.revision))
    return WorkspaceDto.of(ws)


@router.post(
    "/workspaces/{workspace_id}/open", response_model=OpenWorkspaceResponse, operation_id="openWorkspace"
)
def open_workspace(workspace_id: str, svc: WorkspacesDep, response: Response) -> OpenWorkspaceResponse:
    ws, report = svc.open(workspace_id)
    response.headers.update(etag(ws.revision))
    return OpenWorkspaceResponse(workspace=WorkspaceDto.of(ws), recovery=RecoveryReportDto.of(report))


@router.post(
    "/workspaces/{workspace_id}/integrity-check",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="startIntegrityCheck",
)
def start_integrity_check(workspace_id: str, svc: WorkspacesDep, response: Response) -> JobAccepted:
    job = svc.start_integrity_check(workspace_id)
    response.headers["Location"] = f"{_PREFIX}/jobs/{job.id}"
    return JobAccepted(job_id=job.id)


@router.get("/jobs/{job_id}", response_model=JobDto, operation_id="getJob", tags=["jobs"])
def get_job(job_id: str, svc: WorkspacesDep) -> JobDto:
    return JobDto.of(svc.job(job_id))


@router.post("/jobs/{job_id}/cancel", response_model=JobDto, operation_id="cancelJob", tags=["jobs"])
def cancel_job(job_id: str, svc: WorkspacesDep) -> JobDto:
    return JobDto.of(svc.cancel_job(job_id))


@router.get("/audit", response_model=AuditPage, operation_id="listAudit", tags=["audit"])
def list_audit(
    svc: WorkspacesDep,
    page: PageDep,
    workspace_id: Annotated[str, Query(alias="workspaceId", max_length=64)],
    at_from: Annotated[str | None, Query(alias="from", max_length=40)] = None,
    at_to: Annotated[str | None, Query(alias="to", max_length=40)] = None,
    file_id: Annotated[str | None, Query(alias="fileId", max_length=64)] = None,
    operation_id: Annotated[str | None, Query(alias="operationId", max_length=64)] = None,
    event_type: Annotated[str | None, Query(alias="eventType", max_length=80)] = None,
) -> AuditPage:
    """Newest first. ``eventType`` ending in ``*`` matches a prefix (``file.*``)."""
    filt = build_filter(at_from, at_to, file_id, operation_id, event_type)
    result = svc.audit_page(workspace_id, page, filt)
    return AuditPage(items=[AuditEntryDto.of(e) for e in result.items], next_cursor=result.next_cursor)


@router.get(
    "/audit/event-types", response_model=AuditEventTypes, operation_id="listAuditEventTypes", tags=["audit"]
)
def list_audit_event_types(
    svc: WorkspacesDep, workspace_id: Annotated[str, Query(alias="workspaceId", max_length=64)]
) -> AuditEventTypes:
    return AuditEventTypes(items=list(svc.audit_event_types(workspace_id)))


@router.post("/audit/verify", response_model=AuditVerifyResponse, operation_id="verifyAudit", tags=["audit"])
def verify_audit(body: AuditVerifyRequest, svc: WorkspacesDep) -> AuditVerifyResponse:
    return AuditVerifyResponse.of(svc.verify_audit(body.workspace_id))
