"""Port for data quality storage (canonical fields, validation, cleaning)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from app.domain.entities.quality import (
    CanonicalField,
    CleaningProfile,
    ColumnMapping,
    DecisionResult,
    Decisions,
    Issue,
    IssueCounts,
    IssueFilter,
    NewCleaningRule,
    NewIssue,
    NewProposal,
    NewValidationRule,
    Proposal,
    ProposalFilter,
    QualityRun,
    RunScope,
    RunStatus,
    SemanticType,
    ValidationProfile,
)
from app.domain.interfaces.ports import Page, PageRequest


class QualityRepository(Protocol):
    # ------------------------------------------------------------ canonical fields + mappings
    def list_fields(self, workspace_id: str) -> list[CanonicalField]: ...

    def create_field(
        self, workspace_id: str, key: str, label_ar: str, label_en: str | None, semantic_type: SemanticType
    ) -> CanonicalField: ...

    def delete_field(self, workspace_id: str, field_id: str) -> None: ...

    def list_mappings(self, workspace_id: str, worksheet_id: str | None = None) -> list[ColumnMapping]: ...

    def set_mappings(
        self, workspace_id: str, worksheet_id: str, mappings: Sequence[tuple[int, str, str]]
    ) -> list[ColumnMapping]:
        """Replace every mapping of the worksheet with ``(col, field_id, method)`` triples."""
        ...

    # ------------------------------------------------------------ validation profiles
    def list_validation_profiles(self, workspace_id: str) -> list[ValidationProfile]: ...

    def get_validation_profile(self, workspace_id: str, profile_id: str) -> ValidationProfile: ...

    def create_validation_profile(
        self,
        workspace_id: str,
        name: str,
        description: str | None,
        is_default: bool,
        rules: Sequence[NewValidationRule],
    ) -> ValidationProfile: ...

    def update_validation_profile(
        self, workspace_id: str, profile_id: str, name: str, description: str | None, is_default: bool
    ) -> ValidationProfile: ...

    def delete_validation_profile(self, workspace_id: str, profile_id: str) -> bool:
        """``True`` = deleted, ``False`` = archived (the profile has runs)."""
        ...

    def add_validation_rule(
        self, workspace_id: str, profile_id: str, rule: NewValidationRule
    ) -> ValidationProfile: ...

    def update_validation_rule(
        self, workspace_id: str, rule_id: str, rule: NewValidationRule
    ) -> ValidationProfile: ...

    def delete_validation_rule(self, workspace_id: str, rule_id: str) -> ValidationProfile: ...

    # ------------------------------------------------------------ cleaning profiles
    def list_cleaning_profiles(self, workspace_id: str) -> list[CleaningProfile]: ...

    def get_cleaning_profile(self, workspace_id: str, profile_id: str) -> CleaningProfile: ...

    def create_cleaning_profile(
        self,
        workspace_id: str,
        name: str,
        description: str | None,
        is_default: bool,
        rules: Sequence[NewCleaningRule],
    ) -> CleaningProfile: ...

    def update_cleaning_profile(
        self,
        workspace_id: str,
        profile_id: str,
        name: str,
        description: str | None,
        is_default: bool,
        rules: Sequence[NewCleaningRule] | None,
    ) -> CleaningProfile: ...

    def delete_cleaning_profile(self, workspace_id: str, profile_id: str) -> bool: ...

    # ------------------------------------------------------------ runs
    def create_run(
        self, workspace_id: str, kind: str, profile_id: str | None, snapshot: dict[str, Any], scope: RunScope
    ) -> QualityRun: ...

    def set_run_job(self, workspace_id: str, kind: str, run_id: str, job_id: str) -> None: ...

    def start_run(self, workspace_id: str, kind: str, run_id: str) -> None: ...

    def finish_run(
        self, workspace_id: str, kind: str, run_id: str, status: RunStatus, stats: dict[str, Any]
    ) -> QualityRun:
        """A completed run supersedes older completed runs whose worksheets it covers."""
        ...

    def get_run(self, workspace_id: str, kind: str, run_id: str) -> QualityRun: ...

    def list_runs(self, workspace_id: str, kind: str, limit: int) -> list[QualityRun]: ...

    # ------------------------------------------------------------ issues
    def add_issues(self, workspace_id: str, run_id: str, issues: Sequence[NewIssue]) -> None: ...

    def list_issues(
        self, workspace_id: str, run_id: str, f: IssueFilter, page: PageRequest
    ) -> Page[Issue]: ...

    def issue_counts(self, workspace_id: str, run_id: str, f: IssueFilter) -> IssueCounts: ...

    def get_issue(self, workspace_id: str, issue_id: str) -> Issue: ...

    def set_issue_status(
        self, workspace_id: str, issue_id: str, status: str, reason: str | None
    ) -> Issue: ...

    # ------------------------------------------------------------ proposals
    def add_proposals(self, workspace_id: str, run_id: str, proposals: Sequence[NewProposal]) -> None: ...

    def list_proposals(
        self, workspace_id: str, run_id: str, f: ProposalFilter, page: PageRequest
    ) -> Page[Proposal]: ...

    def proposal_counts(self, workspace_id: str, run_id: str) -> dict[str, Any]: ...

    def decide(self, workspace_id: str, run_id: str, decisions: Decisions) -> DecisionResult:
        """Approve/reject; an approval of a cell that changed since the run marks it ``stale``."""
        ...

    def approved_proposals(
        self, workspace_id: str, run_id: str, ids: Sequence[str] | None, file_id: str | None, limit: int
    ) -> tuple[list[Proposal], int]:
        """Approved proposals of ONE file (the given one, else the first that has any) + how many
        approved proposals remain in the run after these."""
        ...

    def mark_stale(self, workspace_id: str, proposal_ids: Sequence[str]) -> None: ...
