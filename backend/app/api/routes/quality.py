"""Canonical fields, column mappings, validation and cleaning (API_CONTRACTS.md §7, §8, §9).

Deviation from the contract table (documented there): collections that belong to a workspace are
nested under ``/workspaces/{workspaceId}/…`` (profiles, runs, canonical fields); entities keep the
flat ``/validation/…`` and ``/cleaning/…`` paths and are located by id. Only ``apply`` endpoints
change cell data, so only they take ``If-Match``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import ContainerDep, IfMatchDep, etag
from app.api.routes.files import FilesDep
from app.api.schemas.files import OperationDto
from app.api.schemas.quality import (
    ApplyDto,
    ApplyRequest,
    ApplySuggestionRequest,
    CleaningProfileDto,
    CleaningProfileListDto,
    CleaningProfileWrite,
    DecisionsDto,
    DecisionsRequest,
    DeletedDto,
    FieldCreate,
    FieldDto,
    FieldListDto,
    IssueCountsDto,
    IssueDto,
    IssuePage,
    IssuePatch,
    MappingDto,
    MappingListDto,
    MappingsPut,
    PreviewDto,
    PreviewRequest,
    ProfileWrite,
    ProposalCountsDto,
    ProposalDto,
    ProposalPage,
    RunAccepted,
    RunDto,
    RunListDto,
    RunRequest,
    ValidationProfileCreate,
    ValidationProfileDto,
    ValidationProfileListDto,
    ValidationRuleWrite,
)
from app.application.use_cases.cleaning import CleaningService
from app.application.use_cases.quality_common import FieldService
from app.application.use_cases.validation import ValidationService
from app.core.config import API_VERSION
from app.domain.entities.quality import IssueFilter, ProposalFilter
from app.domain.interfaces.ports import PageRequest
from app.domain.rules.cleaning import describe_invisible

router = APIRouter()
_PREFIX = f"/api/{API_VERSION}"
_ID = Annotated[str, Query(max_length=64)]


def get_validation(container: ContainerDep) -> ValidationService:
    return container.validation


def get_cleaning(container: ContainerDep) -> CleaningService:
    return container.cleaning


def get_fields(container: ContainerDep) -> FieldService:
    return container.fields


ValidationDep = Annotated[ValidationService, Depends(get_validation)]
CleaningDep = Annotated[CleaningService, Depends(get_cleaning)]
FieldsDep = Annotated[FieldService, Depends(get_fields)]
Limit = Annotated[int, Query(ge=1, le=500)]


def _accepted(response: Response, run_id: str, job_id: str) -> RunAccepted:
    response.headers["Location"] = f"{_PREFIX}/jobs/{job_id}"
    return RunAccepted(run_id=run_id, job_id=job_id)


def _deleted(deleted: bool) -> DeletedDto:
    return DeletedDto(deleted=deleted, archived=not deleted)


# ================================================================== canonical fields + mappings
@router.get(
    "/workspaces/{workspace_id}/canonical-fields",
    response_model=FieldListDto,
    operation_id="listCanonicalFields",
    tags=["fields"],
)
def list_fields(workspace_id: str, fields: FieldsDep, svc: FilesDep) -> FieldListDto:
    svc.open_workspace(workspace_id)
    return FieldListDto(items=[FieldDto.of(f) for f in fields.list_fields(workspace_id)])


@router.post(
    "/workspaces/{workspace_id}/canonical-fields",
    response_model=FieldDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createCanonicalField",
    tags=["fields"],
)
def create_field(workspace_id: str, body: FieldCreate, fields: FieldsDep, svc: FilesDep) -> FieldDto:
    svc.open_workspace(workspace_id, write=True)
    return FieldDto.of(
        fields.create_field(workspace_id, body.key, body.label_ar, body.label_en, body.semantic_type)
    )


@router.delete(
    "/canonical-fields/{field_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteCanonicalField",
    tags=["fields"],
)
def delete_field(field_id: str, fields: FieldsDep, svc: FilesDep) -> Response:
    ws = svc.locate("canonical_field", field_id)
    svc.open_workspace(ws, write=True)
    fields.delete_field(ws, field_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/workspaces/{workspace_id}/column-mappings",
    response_model=MappingListDto,
    operation_id="listColumnMappings",
    tags=["fields"],
)
def list_mappings(
    workspace_id: str, fields: FieldsDep, svc: FilesDep, worksheet_id: _ID | None = None
) -> MappingListDto:
    svc.open_workspace(workspace_id)
    return MappingListDto(items=[MappingDto.of(m) for m in fields.mappings(workspace_id, worksheet_id)])


@router.put(
    "/workspaces/{workspace_id}/column-mappings",
    response_model=MappingListDto,
    operation_id="putColumnMappings",
    tags=["fields"],
)
def put_mappings(workspace_id: str, body: MappingsPut, fields: FieldsDep, svc: FilesDep) -> MappingListDto:
    svc.open_workspace(workspace_id, write=True)
    triples = [(m.col, m.canonical_field_id, m.method) for m in body.mappings]
    return MappingListDto(
        items=[MappingDto.of(m) for m in fields.set_mappings(workspace_id, body.worksheet_id, triples)]
    )


# ================================================================== validation
@router.get(
    "/workspaces/{workspace_id}/validation/profiles",
    response_model=ValidationProfileListDto,
    operation_id="listValidationProfiles",
    tags=["validation"],
)
def list_validation_profiles(
    workspace_id: str, val: ValidationDep, svc: FilesDep
) -> ValidationProfileListDto:
    svc.open_workspace(workspace_id, write=True)  # the first call creates the starter profile
    return ValidationProfileListDto(
        items=[ValidationProfileDto.of(p) for p in val.list_profiles(workspace_id)]
    )


@router.post(
    "/workspaces/{workspace_id}/validation/profiles",
    response_model=ValidationProfileDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createValidationProfile",
    tags=["validation"],
)
def create_validation_profile(
    workspace_id: str, body: ValidationProfileCreate, val: ValidationDep, svc: FilesDep
) -> ValidationProfileDto:
    svc.open_workspace(workspace_id, write=True)
    rules = [r.to_input() for r in body.rules]
    return ValidationProfileDto.of(
        val.create_profile(workspace_id, body.name, body.description, body.is_default, rules)
    )


@router.get(
    "/validation/profiles/{profile_id}",
    response_model=ValidationProfileDto,
    operation_id="getValidationProfile",
    tags=["validation"],
)
def get_validation_profile(profile_id: str, val: ValidationDep, svc: FilesDep) -> ValidationProfileDto:
    ws = svc.locate("validation_profile", profile_id)
    return ValidationProfileDto.of(val.get_profile(ws, profile_id))


@router.put(
    "/validation/profiles/{profile_id}",
    response_model=ValidationProfileDto,
    operation_id="updateValidationProfile",
    tags=["validation"],
)
def update_validation_profile(
    profile_id: str, body: ProfileWrite, val: ValidationDep, svc: FilesDep
) -> ValidationProfileDto:
    ws = svc.locate("validation_profile", profile_id)
    svc.open_workspace(ws, write=True)
    return ValidationProfileDto.of(
        val.update_profile(ws, profile_id, body.name, body.description, body.is_default)
    )


@router.delete(
    "/validation/profiles/{profile_id}",
    response_model=DeletedDto,
    operation_id="deleteValidationProfile",
    tags=["validation"],
)
def delete_validation_profile(profile_id: str, val: ValidationDep, svc: FilesDep) -> DeletedDto:
    ws = svc.locate("validation_profile", profile_id)
    svc.open_workspace(ws, write=True)
    return _deleted(val.delete_profile(ws, profile_id))


@router.post(
    "/validation/profiles/{profile_id}/rules",
    response_model=ValidationProfileDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="addValidationRule",
    tags=["validation"],
)
def add_validation_rule(
    profile_id: str, body: ValidationRuleWrite, val: ValidationDep, svc: FilesDep
) -> ValidationProfileDto:
    ws = svc.locate("validation_profile", profile_id)
    svc.open_workspace(ws, write=True)
    return ValidationProfileDto.of(val.add_rule(ws, profile_id, body.to_input()))


@router.put(
    "/validation/rules/{rule_id}",
    response_model=ValidationProfileDto,
    operation_id="updateValidationRule",
    tags=["validation"],
)
def update_validation_rule(
    rule_id: str, body: ValidationRuleWrite, val: ValidationDep, svc: FilesDep
) -> ValidationProfileDto:
    ws = svc.locate("validation_rule", rule_id)
    svc.open_workspace(ws, write=True)
    return ValidationProfileDto.of(val.update_rule(ws, rule_id, body.to_input()))


@router.delete(
    "/validation/rules/{rule_id}",
    response_model=ValidationProfileDto,
    operation_id="deleteValidationRule",
    tags=["validation"],
)
def delete_validation_rule(rule_id: str, val: ValidationDep, svc: FilesDep) -> ValidationProfileDto:
    ws = svc.locate("validation_rule", rule_id)
    svc.open_workspace(ws, write=True)
    return ValidationProfileDto.of(val.delete_rule(ws, rule_id))


@router.post(
    "/workspaces/{workspace_id}/validation/runs",
    response_model=RunAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="startValidationRun",
    tags=["validation"],
)
def start_validation_run(
    workspace_id: str, body: RunRequest, val: ValidationDep, svc: FilesDep, response: Response
) -> RunAccepted:
    svc.open_workspace(workspace_id, write=True)
    run, job = val.start_run(workspace_id, body.profile_id, body.scope.to_domain())
    return _accepted(response, run.id, job.id)


@router.get(
    "/workspaces/{workspace_id}/validation/runs",
    response_model=RunListDto,
    operation_id="listValidationRuns",
    tags=["validation"],
)
def list_validation_runs(
    workspace_id: str, val: ValidationDep, svc: FilesDep, limit: Limit = 20
) -> RunListDto:
    svc.open_workspace(workspace_id)
    return RunListDto(items=[RunDto.of(r) for r in val.list_runs(workspace_id, limit)])


@router.get(
    "/validation/runs/{run_id}", response_model=RunDto, operation_id="getValidationRun", tags=["validation"]
)
def get_validation_run(run_id: str, val: ValidationDep, svc: FilesDep) -> RunDto:
    ws = svc.locate("validation_run", run_id)
    return RunDto.of(val.get_run(ws, run_id))


@router.get(
    "/validation/runs/{run_id}/issues",
    response_model=IssuePage,
    operation_id="listValidationIssues",
    tags=["validation"],
)
def list_issues(
    run_id: str,
    val: ValidationDep,
    svc: FilesDep,
    severity: Annotated[str | None, Query(pattern="^(critical|warning|info)$")] = None,
    status_filter: Annotated[
        str | None, Query(alias="status", pattern="^(open|resolved|ignored|superseded)$")
    ] = None,
    worksheet_id: _ID | None = None,
    rule_id: _ID | None = None,
    cursor: Annotated[str | None, Query(max_length=20)] = None,
    limit: Limit = 50,
) -> IssuePage:
    ws = svc.locate("validation_run", run_id)
    page = val.issues(
        ws, run_id, IssueFilter(severity, status_filter, worksheet_id, rule_id), PageRequest(limit, cursor)
    )
    return IssuePage(items=[IssueDto.of(i) for i in page.items], next_cursor=page.next_cursor)


@router.get(
    "/validation/runs/{run_id}/counts",
    response_model=IssueCountsDto,
    operation_id="getValidationCounts",
    tags=["validation"],
)
def issue_counts(
    run_id: str, val: ValidationDep, svc: FilesDep, worksheet_id: _ID | None = None
) -> IssueCountsDto:
    ws = svc.locate("validation_run", run_id)
    return IssueCountsDto.of(val.counts(ws, run_id, worksheet_id))


@router.patch(
    "/validation/issues/{issue_id}",
    response_model=IssueDto,
    operation_id="updateValidationIssue",
    tags=["validation"],
)
def patch_issue(issue_id: str, body: IssuePatch, val: ValidationDep, svc: FilesDep) -> IssueDto:
    ws = svc.locate("validation_issue", issue_id)
    svc.open_workspace(ws, write=True)
    return IssueDto.of(val.set_issue_status(ws, issue_id, body.status, body.reason))


@router.post(
    "/validation/issues/{issue_id}/apply-suggestion",
    response_model=OperationDto,
    operation_id="applyIssueSuggestion",
    tags=["validation"],
    responses={
        409: {"description": "Stale value, blocked by a preservation risk, or risks need acknowledgement"},
        412: {"description": "If-Match does not match"},
        428: {"description": "If-Match missing"},
    },
)
def apply_suggestion(
    issue_id: str,
    body: ApplySuggestionRequest,
    val: ValidationDep,
    svc: FilesDep,
    revision: IfMatchDep,
    response: Response,
) -> OperationDto:
    ws = svc.locate("validation_issue", issue_id)
    svc.open_workspace(ws, write=True)
    op = val.apply_suggestion(ws, issue_id, tuple(body.acknowledged_risks), revision)
    response.headers.update(etag(op.revision))
    return OperationDto.of(op)


# ================================================================== cleaning
@router.post(
    "/cleaning/preview", response_model=PreviewDto, operation_id="previewCleaning", tags=["cleaning"]
)
def preview_cleaning(body: PreviewRequest, clean: CleaningDep) -> PreviewDto:
    return PreviewDto.of(clean.preview(body.value.to_domain(), [r.to_input() for r in body.rules]))


@router.get(
    "/workspaces/{workspace_id}/cleaning/profiles",
    response_model=CleaningProfileListDto,
    operation_id="listCleaningProfiles",
    tags=["cleaning"],
)
def list_cleaning_profiles(workspace_id: str, clean: CleaningDep, svc: FilesDep) -> CleaningProfileListDto:
    svc.open_workspace(workspace_id, write=True)  # the first call creates the default profile
    return CleaningProfileListDto(items=[CleaningProfileDto.of(p) for p in clean.list_profiles(workspace_id)])


@router.post(
    "/workspaces/{workspace_id}/cleaning/profiles",
    response_model=CleaningProfileDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createCleaningProfile",
    tags=["cleaning"],
)
def create_cleaning_profile(
    workspace_id: str, body: CleaningProfileWrite, clean: CleaningDep, svc: FilesDep
) -> CleaningProfileDto:
    svc.open_workspace(workspace_id, write=True)
    rules = None if body.rules is None else [r.to_input() for r in body.rules]
    return CleaningProfileDto.of(
        clean.create_profile(workspace_id, body.name, body.description, body.is_default, rules)
    )


@router.get(
    "/cleaning/profiles/{profile_id}",
    response_model=CleaningProfileDto,
    operation_id="getCleaningProfile",
    tags=["cleaning"],
)
def get_cleaning_profile(profile_id: str, clean: CleaningDep, svc: FilesDep) -> CleaningProfileDto:
    ws = svc.locate("cleaning_profile", profile_id)
    return CleaningProfileDto.of(clean.get_profile(ws, profile_id))


@router.put(
    "/cleaning/profiles/{profile_id}",
    response_model=CleaningProfileDto,
    operation_id="updateCleaningProfile",
    tags=["cleaning"],
)
def update_cleaning_profile(
    profile_id: str, body: CleaningProfileWrite, clean: CleaningDep, svc: FilesDep
) -> CleaningProfileDto:
    ws = svc.locate("cleaning_profile", profile_id)
    svc.open_workspace(ws, write=True)
    rules = None if body.rules is None else [r.to_input() for r in body.rules]
    return CleaningProfileDto.of(
        clean.update_profile(ws, profile_id, body.name, body.description, body.is_default, rules)
    )


@router.delete(
    "/cleaning/profiles/{profile_id}",
    response_model=DeletedDto,
    operation_id="deleteCleaningProfile",
    tags=["cleaning"],
)
def delete_cleaning_profile(profile_id: str, clean: CleaningDep, svc: FilesDep) -> DeletedDto:
    ws = svc.locate("cleaning_profile", profile_id)
    svc.open_workspace(ws, write=True)
    return _deleted(clean.delete_profile(ws, profile_id))


@router.post(
    "/workspaces/{workspace_id}/cleaning/runs",
    response_model=RunAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="startCleaningRun",
    tags=["cleaning"],
)
def start_cleaning_run(
    workspace_id: str, body: RunRequest, clean: CleaningDep, svc: FilesDep, response: Response
) -> RunAccepted:
    svc.open_workspace(workspace_id, write=True)
    run, job = clean.start_run(workspace_id, body.profile_id, body.scope.to_domain())
    return _accepted(response, run.id, job.id)


@router.get(
    "/workspaces/{workspace_id}/cleaning/runs",
    response_model=RunListDto,
    operation_id="listCleaningRuns",
    tags=["cleaning"],
)
def list_cleaning_runs(workspace_id: str, clean: CleaningDep, svc: FilesDep, limit: Limit = 20) -> RunListDto:
    svc.open_workspace(workspace_id)
    return RunListDto(items=[RunDto.of(r) for r in clean.list_runs(workspace_id, limit)])


@router.get(
    "/cleaning/runs/{run_id}", response_model=RunDto, operation_id="getCleaningRun", tags=["cleaning"]
)
def get_cleaning_run(run_id: str, clean: CleaningDep, svc: FilesDep) -> RunDto:
    ws = svc.locate("cleaning_run", run_id)
    return RunDto.of(clean.get_run(ws, run_id))


@router.get(
    "/cleaning/runs/{run_id}/proposals",
    response_model=ProposalPage,
    operation_id="listCleaningProposals",
    tags=["cleaning"],
)
def list_proposals(
    run_id: str,
    clean: CleaningDep,
    svc: FilesDep,
    status_filter: Annotated[
        str | None, Query(alias="status", pattern="^(proposed|approved|rejected|applied|reverted|stale)$")
    ] = None,
    rule_type: Annotated[str | None, Query(pattern="^[a-z_]{1,40}$")] = None,
    worksheet_id: _ID | None = None,
    file_id: _ID | None = None,
    cursor: Annotated[str | None, Query(max_length=20)] = None,
    limit: Limit = 50,
) -> ProposalPage:
    ws = svc.locate("cleaning_run", run_id)
    page = clean.proposals(
        ws,
        run_id,
        ProposalFilter(status_filter, rule_type, worksheet_id, file_id),
        PageRequest(limit, cursor),
    )
    return ProposalPage(
        items=[
            ProposalDto.of(p, describe_invisible(p.original.raw) if p.original.t == "s" else [])
            for p in page.items
        ],
        next_cursor=page.next_cursor,
    )


@router.get(
    "/cleaning/runs/{run_id}/counts",
    response_model=ProposalCountsDto,
    operation_id="getCleaningCounts",
    tags=["cleaning"],
)
def proposal_counts(run_id: str, clean: CleaningDep, svc: FilesDep) -> ProposalCountsDto:
    ws = svc.locate("cleaning_run", run_id)
    counts = clean.counts(ws, run_id)
    return ProposalCountsDto(by_status=counts["byStatus"], by_rule=counts["byRule"])


@router.post(
    "/cleaning/runs/{run_id}/decisions",
    response_model=DecisionsDto,
    operation_id="decideCleaningProposals",
    tags=["cleaning"],
)
def decide(run_id: str, body: DecisionsRequest, clean: CleaningDep, svc: FilesDep) -> DecisionsDto:
    ws = svc.locate("cleaning_run", run_id)
    svc.open_workspace(ws, write=True)
    return DecisionsDto.of(clean.decide(ws, run_id, body.to_domain()))


@router.post(
    "/cleaning/runs/{run_id}/apply",
    response_model=ApplyDto,
    operation_id="applyCleaningProposals",
    tags=["cleaning"],
    responses={
        409: {
            "description": "Stale proposals, blocked by a preservation risk, or risks need acknowledgement"
        },
        412: {"description": "If-Match does not match"},
        428: {"description": "If-Match missing"},
    },
)
def apply_proposals(
    run_id: str,
    body: ApplyRequest,
    clean: CleaningDep,
    svc: FilesDep,
    revision: IfMatchDep,
    response: Response,
) -> ApplyDto:
    ws = svc.locate("cleaning_run", run_id)
    svc.open_workspace(ws, write=True)
    result = clean.apply(
        ws, run_id, body.proposal_ids, body.file_id, tuple(body.acknowledged_risks), revision
    )
    response.headers.update(etag(result.operation.revision))
    return ApplyDto.of(result)
