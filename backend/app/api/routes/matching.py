"""Matching (API_CONTRACTS.md §9). Collections are nested under the workspace like Phase 5;
entities keep flat ``/matching/…`` paths located by id. Nothing here changes cell data, so no
endpoint takes ``If-Match`` and none creates an operation (test L)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import ContainerDep
from app.api.routes.files import FilesDep
from app.api.schemas.matching import (
    ApplyTemplateRequest,
    ColumnSuggestionDto,
    ColumnSuggestionListDto,
    GroupCountsDto,
    GroupDecisionRequest,
    GroupDetailDto,
    GroupStatusDto,
    GroupTypeDto,
    MatchClassDto,
    MatchGroupDto,
    MatchGroupPage,
    MatchingProfileDto,
    MatchingProfileListDto,
    MatchingProfileWrite,
    MatchingRunDto,
    MatchingRunListDto,
    MatchingRunRequest,
    MatchingTemplateDto,
    MatchingTemplateListDto,
    SuggestRequest,
    TemplateMatchDto,
)
from app.api.schemas.quality import DeletedDto, RunAccepted
from app.application.use_cases.matching import MatchingService
from app.core.config import API_VERSION
from app.domain.entities.matching import GroupAction, GroupFilter, GroupStatus
from app.domain.interfaces.ports import PageRequest
from app.domain.rules.matching import GroupType, MatchClass

router = APIRouter()
_PREFIX = f"/api/{API_VERSION}"


def get_matching(container: ContainerDep) -> MatchingService:
    return container.matching


MatchingDep = Annotated[MatchingService, Depends(get_matching)]
Limit = Annotated[int, Query(ge=1, le=500)]


# ================================================================== profiles
@router.get(
    "/workspaces/{workspace_id}/matching/profiles",
    response_model=MatchingProfileListDto,
    operation_id="listMatchingProfiles",
    tags=["matching"],
)
def list_profiles(workspace_id: str, m: MatchingDep, svc: FilesDep) -> MatchingProfileListDto:
    svc.open_workspace(workspace_id)
    return MatchingProfileListDto(items=[MatchingProfileDto.of(p) for p in m.list_profiles(workspace_id)])


@router.post(
    "/workspaces/{workspace_id}/matching/profiles",
    response_model=MatchingProfileDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createMatchingProfile",
    tags=["matching"],
)
def create_profile(
    workspace_id: str, body: MatchingProfileWrite, m: MatchingDep, svc: FilesDep
) -> MatchingProfileDto:
    svc.open_workspace(workspace_id, write=True)
    return MatchingProfileDto.of(m.create_profile(workspace_id, body.to_input()))


@router.get(
    "/matching/profiles/{profile_id}",
    response_model=MatchingProfileDto,
    operation_id="getMatchingProfile",
    tags=["matching"],
)
def get_profile(profile_id: str, m: MatchingDep, svc: FilesDep) -> MatchingProfileDto:
    ws = svc.locate("matching_profile", profile_id)
    return MatchingProfileDto.of(m.get_profile(ws, profile_id))


@router.put(
    "/matching/profiles/{profile_id}",
    response_model=MatchingProfileDto,
    operation_id="updateMatchingProfile",
    tags=["matching"],
    responses={412: {"description": "version does not match (the profile was changed meanwhile)"}},
)
def update_profile(
    profile_id: str, body: MatchingProfileWrite, m: MatchingDep, svc: FilesDep
) -> MatchingProfileDto:
    ws = svc.locate("matching_profile", profile_id)
    svc.open_workspace(ws, write=True)
    return MatchingProfileDto.of(m.update_profile(ws, profile_id, body.to_input(), body.version))


@router.delete(
    "/matching/profiles/{profile_id}",
    response_model=DeletedDto,
    operation_id="deleteMatchingProfile",
    tags=["matching"],
)
def delete_profile(profile_id: str, m: MatchingDep, svc: FilesDep) -> DeletedDto:
    ws = svc.locate("matching_profile", profile_id)
    svc.open_workspace(ws, write=True)
    deleted = m.delete_profile(ws, profile_id)
    return DeletedDto(deleted=deleted, archived=not deleted)


@router.post(
    "/workspaces/{workspace_id}/matching/column-suggestions",
    response_model=ColumnSuggestionListDto,
    operation_id="suggestMatchingColumns",
    tags=["matching"],
)
def suggest_columns(
    workspace_id: str, body: SuggestRequest, m: MatchingDep, svc: FilesDep
) -> ColumnSuggestionListDto:
    svc.open_workspace(workspace_id)
    items = m.suggest_columns(workspace_id, body.source_worksheet_id, body.target_worksheet_id)
    return ColumnSuggestionListDto(items=[ColumnSuggestionDto.of(s) for s in items])


# ================================================================== rule templates (Phase 8.1)
@router.get(
    "/workspaces/{workspace_id}/matching/templates",
    response_model=MatchingTemplateListDto,
    operation_id="listMatchingTemplates",
    tags=["matching"],
)
def list_templates(workspace_id: str, m: MatchingDep, svc: FilesDep) -> MatchingTemplateListDto:
    svc.open_workspace(workspace_id)
    return MatchingTemplateListDto(items=[MatchingTemplateDto.of(t) for t in m.list_templates(workspace_id)])


@router.delete(
    "/workspaces/{workspace_id}/matching/templates/{template_id}",
    response_model=DeletedDto,
    operation_id="deleteMatchingTemplate",
    tags=["matching"],
)
def delete_template(workspace_id: str, template_id: str, m: MatchingDep, svc: FilesDep) -> DeletedDto:
    svc.open_workspace(workspace_id, write=True)
    deleted = m.delete_template(workspace_id, template_id)
    return DeletedDto(deleted=deleted, archived=False)


@router.post(
    "/workspaces/{workspace_id}/matching/templates/apply",
    response_model=TemplateMatchDto | None,
    operation_id="applyMatchingTemplate",
    tags=["matching"],
)
def apply_template(
    workspace_id: str, body: ApplyTemplateRequest, m: MatchingDep, svc: FilesDep
) -> TemplateMatchDto | None:
    """The saved comparison fields that fit the chosen sheets (by header name), or null."""
    svc.open_workspace(workspace_id)
    match = m.apply_template(
        workspace_id, body.source_worksheet_id, body.target_worksheet_id, body.template_id
    )
    return TemplateMatchDto.of(match) if match else None


# ================================================================== runs
@router.post(
    "/workspaces/{workspace_id}/matching/runs",
    response_model=RunAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="startMatchingRun",
    tags=["matching"],
)
def start_run(
    workspace_id: str, body: MatchingRunRequest, m: MatchingDep, svc: FilesDep, response: Response
) -> RunAccepted:
    svc.open_workspace(workspace_id, write=True)
    run, job = m.start_run(workspace_id, body.profile_id)
    response.headers["Location"] = f"{_PREFIX}/jobs/{job.id}"
    return RunAccepted(run_id=run.id, job_id=job.id)


@router.get(
    "/workspaces/{workspace_id}/matching/runs",
    response_model=MatchingRunListDto,
    operation_id="listMatchingRuns",
    tags=["matching"],
)
def list_runs(workspace_id: str, m: MatchingDep, svc: FilesDep, limit: Limit = 20) -> MatchingRunListDto:
    svc.open_workspace(workspace_id)
    return MatchingRunListDto(items=[MatchingRunDto.of(r) for r in m.list_runs(workspace_id, limit)])


@router.get(
    "/matching/runs/{run_id}", response_model=MatchingRunDto, operation_id="getMatchingRun", tags=["matching"]
)
def get_run(run_id: str, m: MatchingDep, svc: FilesDep) -> MatchingRunDto:
    ws = svc.locate("matching_run", run_id)
    return MatchingRunDto.of(m.get_run(ws, run_id))


@router.get(
    "/matching/runs/{run_id}/groups",
    response_model=MatchGroupPage,
    operation_id="listMatchGroups",
    tags=["matching"],
)
def list_groups(
    run_id: str,
    m: MatchingDep,
    svc: FilesDep,
    classification: MatchClassDto | None = None,
    group_status: Annotated[GroupStatusDto | None, Query(alias="status")] = None,
    group_type: Annotated[GroupTypeDto | None, Query(alias="groupType")] = None,
    cursor: Annotated[str | None, Query(max_length=32)] = None,
    limit: Limit = 50,
) -> MatchGroupPage:
    ws = svc.locate("matching_run", run_id)
    f = GroupFilter(
        MatchClass(classification) if classification else None,
        GroupStatus(group_status) if group_status else None,
        GroupType(group_type) if group_type else None,
    )
    page = m.list_groups(ws, run_id, f, PageRequest(limit=limit, cursor=cursor))
    return MatchGroupPage(items=[MatchGroupDto.of(g) for g in page.items], next_cursor=page.next_cursor)


@router.get(
    "/matching/runs/{run_id}/counts",
    response_model=GroupCountsDto,
    operation_id="getMatchGroupCounts",
    tags=["matching"],
)
def group_counts(run_id: str, m: MatchingDep, svc: FilesDep) -> GroupCountsDto:
    ws = svc.locate("matching_run", run_id)
    return GroupCountsDto.of(m.group_counts(ws, run_id))


@router.get(
    "/matching/groups/{group_id}",
    response_model=GroupDetailDto,
    operation_id="getMatchGroup",
    tags=["matching"],
)
def get_group(group_id: str, m: MatchingDep, svc: FilesDep) -> GroupDetailDto:
    ws = svc.locate("match_group", group_id)
    return GroupDetailDto.of(m.get_group(ws, group_id))


@router.post(
    "/matching/groups/{group_id}/decision",
    response_model=GroupDetailDto,
    operation_id="decideMatchGroup",
    tags=["matching"],
)
def decide(group_id: str, body: GroupDecisionRequest, m: MatchingDep, svc: FilesDep) -> GroupDetailDto:
    ws = svc.locate("match_group", group_id)
    svc.open_workspace(ws, write=True)
    detail = m.decide(ws, group_id, GroupAction(body.action), body.candidate_id, body.reason, body.record_uid)
    return GroupDetailDto.of(detail)
