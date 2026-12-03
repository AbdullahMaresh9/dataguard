"""Ports for matching: persistence and the similarity / blocking engine (ARCHITECTURE.md M6)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.domain.entities.matching import (
    Candidate,
    CandidateStatus,
    GroupCounts,
    GroupDetail,
    GroupFilter,
    GroupStatus,
    MatchGroup,
    MatchingProfile,
    MatchingRun,
    MatchingTemplate,
    NewGroup,
    ProfileInput,
    TemplateField,
)
from app.domain.entities.quality import RunStatus
from app.domain.interfaces.ports import Page, PageRequest
from app.domain.rules.matching import Comparator, MatchField, MissingPolicy, Thresholds


@dataclass(frozen=True, slots=True)
class MatchSpec:
    """Prepared input of one matching run (all strings already normalised by the domain)."""

    fields: tuple[MatchField, ...]  # compared fields only, in score order
    left: Sequence[Sequence[str]]  # per field: prepared value of each left record ("" = missing)
    right: Sequence[Sequence[str]] | None  # per field, right records; None = self match
    left_keys: Sequence[Sequence[str]]  # per blocking key: key of each left record ("" = none)
    right_keys: Sequence[Sequence[str]] | None
    key_labels: Sequence[str]  # per blocking key, for the statistics ("B:first_token")
    max_block_size: int
    window: int | None
    thresholds: Thresholds
    default_missing: MissingPolicy
    full_compare_limit: int  # all-to-all comparison allowed up to this many pairs (no keys)
    max_pairs: int
    # per blocking key: index (into ``fields``) of the field the key comes from; the sorted
    # neighbourhood inside an oversized block orders records by that field's full value
    key_fields: Sequence[int] = ()


@dataclass(frozen=True, slots=True)
class ScoredPair:
    left: int
    right: int
    sims: tuple[float | None, ...]  # raw similarity per field, None = missing


@dataclass(frozen=True, slots=True)
class MatchOutput:
    pairs: list[ScoredPair]  # pairs whose score can reach a stored class, ordered by (left, right)
    compared: int  # unique pairs scored
    stats: dict[str, Any] = field(default_factory=dict)  # blocking statistics


class MatchEngine(Protocol):
    def similarity(self, comparator: Comparator, a: str, b: str, tolerance: float = 0.0) -> float:
        """0..1 similarity of two prepared values."""
        ...

    def match(
        self, spec: MatchSpec, cancel: Callable[[], None], progress: Callable[[float], None]
    ) -> MatchOutput:
        """Blocking + scoring. ``cancel`` raises when the job is cancelled."""
        ...

    def similarities(
        self, spec: MatchSpec, pairs: Sequence[tuple[int, int]]
    ) -> list[tuple[float | None, ...]]:
        """Per-field similarities (None = missing) of explicit (left, right) record pairs."""
        ...


class MatchingRepository(Protocol):
    # profiles
    def list_profiles(self, workspace_id: str) -> list[MatchingProfile]: ...

    def get_profile(self, workspace_id: str, profile_id: str) -> MatchingProfile: ...

    def create_profile(self, workspace_id: str, data: ProfileInput) -> MatchingProfile: ...

    def update_profile(
        self, workspace_id: str, profile_id: str, data: ProfileInput, expected_version: int | None
    ) -> MatchingProfile: ...

    def delete_profile(self, workspace_id: str, profile_id: str) -> bool:
        """True when deleted, False when archived (the profile has runs)."""
        ...

    # runs
    def create_run(
        self, workspace_id: str, profile: MatchingProfile, snapshot: dict[str, Any]
    ) -> MatchingRun: ...

    def set_run_job(self, workspace_id: str, run_id: str, job_id: str) -> None: ...

    def start_run(self, workspace_id: str, run_id: str) -> None: ...

    def finish_run(
        self, workspace_id: str, run_id: str, status: RunStatus, stats: dict[str, Any]
    ) -> MatchingRun: ...

    def get_run(self, workspace_id: str, run_id: str) -> MatchingRun: ...

    def list_runs(self, workspace_id: str, limit: int) -> list[MatchingRun]: ...

    # results
    def add_groups(self, workspace_id: str, run_id: str, groups: Sequence[NewGroup]) -> None: ...

    def list_groups(
        self, workspace_id: str, run_id: str, f: GroupFilter, page: PageRequest
    ) -> Page[MatchGroup]: ...

    def group_counts(self, workspace_id: str, run_id: str) -> GroupCounts: ...

    def get_group(self, workspace_id: str, group_id: str) -> GroupDetail: ...

    def set_group_status(
        self, workspace_id: str, group_id: str, status: GroupStatus, reason: str | None
    ) -> MatchGroup: ...

    def set_group_primary(
        self, workspace_id: str, group_id: str, record_uid: str, reason: str | None
    ) -> None: ...

    def set_candidate_status(
        self, workspace_id: str, candidate_id: str, status: CandidateStatus, reason: str | None
    ) -> Candidate: ...

    # Phase 8.1: freshness of results and reusable rule templates
    def changed_records(self, workspace_id: str, run_id: str, uids: Sequence[str]) -> set[str]:
        """Records among ``uids`` edited, moved or deleted since the run (its own decisions excluded)."""
        ...

    def list_templates(self, workspace_id: str) -> list[MatchingTemplate]: ...

    def save_template(
        self,
        workspace_id: str,
        name: str,
        purpose: str,
        fields: Sequence[TemplateField],
        settings: dict[str, Any],
        source_profile_id: str | None,
    ) -> MatchingTemplate: ...

    def delete_template(self, workspace_id: str, template_id: str) -> bool: ...

    def touch_template(self, workspace_id: str, template_id: str) -> None: ...
