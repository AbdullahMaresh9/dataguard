"""Validation service (SRS FR-05, API_CONTRACTS.md §7).

A run checks the current cell values of the worksheets in scope against a profile snapshot and
stores *issues*. Validation never changes data; fixing a value is a normal edit (or "apply the
suggestion", which is a ``cell_set`` operation that resolves the issue in the same transaction).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.application.use_cases.operations import CellSetItem, CellSetRequest, OperationService
from app.application.use_cases.quality_common import (
    MAX_STORED_RESULTS,
    RESULT_BATCH,
    ScopeResolver,
    SheetTarget,
    check_name,
    run_job,
    scan_rows,
)
from app.domain.entities.job import Job
from app.domain.entities.operations import Operation
from app.domain.entities.quality import (
    Issue,
    IssueCounts,
    IssueFilter,
    IssueStatus,
    NewIssue,
    NewValidationRule,
    QualityRun,
    RuleTarget,
    RunScope,
    ValidationProfile,
)
from app.domain.errors import NotFoundError, ValidationFailedError
from app.domain.interfaces.files import FileRepository
from app.domain.interfaces.ports import JobContext, JobRunner, Page, PageRequest
from app.domain.interfaces.quality import QualityRepository
from app.domain.rules.cleaning import value_hash
from app.domain.rules.validation import (
    RuleConfigError,
    Severity,
    UniqueTracker,
    ValidationRuleType,
    check_cell,
    check_cross,
    check_params,
)
from app.domain.value_objects.cell import CellValue, cell_ref

KIND = "validation"
MAX_RULES = 200
MAX_REASON = 1_000
SCOPES = ("file", "sheet", "column", "row", "cell")


@dataclass(frozen=True, slots=True)
class RuleInput:
    rule_type: str
    scope: str
    target: RuleTarget
    params: dict[str, Any]
    severity: str
    enabled: bool = True


@dataclass(slots=True)
class _Plan:
    rule_id: str
    rule_type: ValidationRuleType
    severity: str
    params: dict[str, Any]
    cols: list[int]
    row_from: int | None
    row_to: int | None
    other_col: int | None = None
    trackers: dict[int, UniqueTracker[tuple[str, int, CellValue | None]]] = field(default_factory=dict)


def default_rules() -> list[NewValidationRule]:
    """The starter profile: empty cells, invisible characters and lost precision on every column."""
    return [
        NewValidationRule(
            "invisible_chars", "sheet", RuleTarget(), {"includeNbsp": True}, Severity.WARNING.value
        ),
        NewValidationRule("numeric_precision", "sheet", RuleTarget(), {}, Severity.CRITICAL.value),
    ]


def _check_rule(rule: RuleInput) -> NewValidationRule:
    try:
        rule_type = ValidationRuleType(rule.rule_type)
    except ValueError as exc:
        raise ValidationFailedError("unknown rule type", {"field": "ruleType"}) from exc
    if rule.scope not in SCOPES:
        raise ValidationFailedError("unknown scope", {"field": "scope"})
    if rule.severity not in tuple(s.value for s in Severity):
        raise ValidationFailedError("unknown severity", {"field": "severity"})
    has_target = rule.target.field_id is not None or rule.target.column is not None
    if rule.scope in ("column", "row", "cell") and not has_target:
        raise ValidationFailedError("this scope needs a target column or field", {"field": "target"})
    if rule_type is ValidationRuleType.CROSS_FIELD and not has_target:
        raise ValidationFailedError("cross-field rules need a target column", {"field": "target"})
    params = dict(rule.params)
    try:
        clean = check_params(rule_type, params)
    except RuleConfigError as exc:
        raise ValidationFailedError("invalid rule parameters", {"field": f"params.{exc.reason}"}) from exc
    for name in ("rowFrom", "rowTo"):
        value = params.get(name)
        if value not in (None, ""):
            if not isinstance(value, int) or not 1 <= value <= 1_048_576:
                raise ValidationFailedError("row out of range", {"field": f"params.{name}"})
            clean[name] = value
    if rule.scope in ("row", "cell") and "rowFrom" not in clean:
        raise ValidationFailedError("this scope needs params.rowFrom", {"field": "params.rowFrom"})
    if rule.scope == "cell":
        clean["rowTo"] = clean["rowFrom"]
    if rule.target.column is not None and not 1 <= rule.target.column.col <= 16_384:
        raise ValidationFailedError("column out of range", {"field": "target.col"})
    return NewValidationRule(rule_type.value, rule.scope, rule.target, clean, rule.severity, rule.enabled)


class ValidationService:
    def __init__(
        self,
        files: FileRepository,
        quality: QualityRepository,
        jobs: JobRunner,
        operations: OperationService,
    ) -> None:
        self._files = files
        self._quality = quality
        self._jobs = jobs
        self._ops = operations
        self._scope = ScopeResolver(files, quality)

    # ------------------------------------------------------------------ profiles
    def list_profiles(self, workspace_id: str) -> list[ValidationProfile]:
        profiles = self._quality.list_validation_profiles(workspace_id)
        if not profiles:  # first visit: a safe starter profile (FR-05)
            self._quality.create_validation_profile(workspace_id, "default", None, True, default_rules())
            profiles = self._quality.list_validation_profiles(workspace_id)
        return profiles

    def get_profile(self, workspace_id: str, profile_id: str) -> ValidationProfile:
        return self._quality.get_validation_profile(workspace_id, profile_id)

    def create_profile(
        self,
        workspace_id: str,
        name: str,
        description: str | None,
        is_default: bool,
        rules: Sequence[RuleInput],
    ) -> ValidationProfile:
        name, description = check_name(name, description)
        if len(rules) > MAX_RULES:
            raise ValidationFailedError("too many rules", {"field": "rules"})
        checked = [_check_rule(r) for r in rules]
        return self._quality.create_validation_profile(workspace_id, name, description, is_default, checked)

    def update_profile(
        self, workspace_id: str, profile_id: str, name: str, description: str | None, is_default: bool
    ) -> ValidationProfile:
        name, description = check_name(name, description)
        return self._quality.update_validation_profile(
            workspace_id, profile_id, name, description, is_default
        )

    def delete_profile(self, workspace_id: str, profile_id: str) -> bool:
        return self._quality.delete_validation_profile(workspace_id, profile_id)

    def add_rule(self, workspace_id: str, profile_id: str, rule: RuleInput) -> ValidationProfile:
        profile = self._quality.get_validation_profile(workspace_id, profile_id)
        if len(profile.rules) >= MAX_RULES:
            raise ValidationFailedError("too many rules", {"field": "rules"})
        return self._quality.add_validation_rule(workspace_id, profile_id, _check_rule(rule))

    def update_rule(self, workspace_id: str, rule_id: str, rule: RuleInput) -> ValidationProfile:
        return self._quality.update_validation_rule(workspace_id, rule_id, _check_rule(rule))

    def delete_rule(self, workspace_id: str, rule_id: str) -> ValidationProfile:
        return self._quality.delete_validation_rule(workspace_id, rule_id)

    # ------------------------------------------------------------------ runs
    def start_run(self, workspace_id: str, profile_id: str, scope: RunScope) -> tuple[QualityRun, Job]:
        profile = self._quality.get_validation_profile(workspace_id, profile_id)
        rules = [r for r in profile.rules if r.enabled]
        if not rules:
            raise ValidationFailedError("the profile has no enabled rules", {"field": "profileId"})
        targets = self._scope.resolve(workspace_id, scope)
        rule_snapshot: list[dict[str, Any]] = [
            {
                "id": r.id,
                "ruleType": r.rule_type,
                "scope": r.scope,
                "fieldId": r.target.field_id,
                "worksheetId": r.target.column.worksheet_id if r.target.column else None,
                "col": r.target.column.col if r.target.column else None,
                "params": r.params,
                "severity": r.severity,
            }
            for r in rules
        ]
        snapshot = {"name": profile.name, "version": profile.version, "rules": rule_snapshot}
        resolved = RunScope(
            tuple(dict.fromkeys(t.file.id for t in targets)), tuple(t.sheet.id for t in targets)
        )
        run = self._quality.create_run(workspace_id, KIND, profile.id, snapshot, resolved)

        def body(ctx: JobContext) -> dict[str, Any]:
            return self._execute(workspace_id, run.id, rule_snapshot, targets, ctx)

        job = run_job(self._jobs, self._quality, workspace_id, KIND, run, body)
        return self._quality.get_run(workspace_id, KIND, run.id), job

    def _plans(self, rules: list[dict[str, Any]], target: SheetTarget) -> list[_Plan]:
        plans: list[_Plan] = []
        for r in rules:
            rule_type = ValidationRuleType(r["ruleType"])
            rule_target = RuleTarget.from_dict(r)
            cols = target.resolve(rule_target, sheet_wide=r["scope"] in ("file", "sheet"))
            if not cols:
                continue
            params = r["params"]
            other: int | None = None
            if rule_type is ValidationRuleType.CROSS_FIELD:
                other = params.get("otherCol")
                if params.get("otherFieldId"):
                    other = target.mappings.get(params["otherFieldId"])
                if other is None:
                    continue
            plans.append(
                _Plan(
                    r["id"],
                    rule_type,
                    r["severity"],
                    params,
                    cols,
                    params.get("rowFrom"),
                    params.get("rowTo"),
                    other,
                )
            )
        return plans

    def _execute(
        self,
        workspace_id: str,
        run_id: str,
        rules: list[dict[str, Any]],
        targets: list[SheetTarget],
        ctx: JobContext,
    ) -> dict[str, Any]:
        total_rows = max(1, sum(t.sheet.record_count for t in targets))
        done_rows = 0
        checked: dict[str, int] = {r["id"]: 0 for r in rules}
        failed: dict[str, int] = {r["id"]: 0 for r in rules}
        severity: dict[str, int] = {s.value: 0 for s in Severity}
        buffer: list[NewIssue] = []
        stored = 0
        truncated = False

        def emit(issue: NewIssue) -> None:
            nonlocal stored, truncated
            failed[issue.rule_id] += 1
            severity[issue.severity] += 1
            if stored >= MAX_STORED_RESULTS:
                truncated = True
                return
            buffer.append(issue)
            stored += 1
            if len(buffer) >= RESULT_BATCH:
                self._quality.add_issues(workspace_id, run_id, buffer)
                buffer.clear()

        for target in targets:
            plans = self._plans(rules, target)
            fid, wid = target.file.id, target.sheet.id
            for batch in scan_rows(self._files, workspace_id, target):
                ctx.raise_if_cancelled()
                for rec in batch:
                    for plan in plans:
                        if (plan.row_from and rec.row < plan.row_from) or (
                            plan.row_to and rec.row > plan.row_to
                        ):
                            continue
                        for col in plan.cols:
                            cell = rec.current_at(col)
                            checked[plan.rule_id] += 1
                            if plan.rule_type is ValidationRuleType.UNIQUE:
                                tracker = plan.trackers.setdefault(col, UniqueTracker(plan.params))
                                tracker.add(rec.row, (rec.uid, rec.row, cell), cell)
                                continue
                            if plan.rule_type is ValidationRuleType.CROSS_FIELD:
                                assert plan.other_col is not None
                                hit = check_cross(
                                    str(plan.params["op"]),
                                    cell,
                                    rec.current_at(plan.other_col),
                                    cell_ref(rec.row, plan.other_col),
                                )
                            else:
                                hit = check_cell(plan.rule_type, plan.params, cell)
                            if hit is not None:
                                emit(
                                    NewIssue(
                                        plan.rule_id,
                                        plan.rule_type.value,
                                        plan.severity,
                                        fid,
                                        wid,
                                        rec.uid,
                                        rec.row,
                                        col,
                                        cell,
                                        hit.key,
                                        hit.params,
                                        hit.suggestion,
                                    )
                                )
                done_rows += len(batch)
                ctx.report(min(0.99, done_rows / total_rows), "validation.checking")
            for plan in plans:
                for col, tracker in plan.trackers.items():
                    for (uid, row, cell), hit in tracker.duplicates():
                        emit(
                            NewIssue(
                                plan.rule_id,
                                plan.rule_type.value,
                                plan.severity,
                                fid,
                                wid,
                                uid,
                                row,
                                col,
                                cell,
                                hit.key,
                                hit.params,
                                None,
                            )
                        )
        if buffer:
            self._quality.add_issues(workspace_id, run_id, buffer)
        return {
            "rows": done_rows,
            "issues": sum(failed.values()),
            "storedIssues": stored,
            "truncated": truncated,
            "bySeverity": severity,
            "rules": [
                {
                    "ruleId": rid,
                    "checked": checked[rid],
                    "failed": failed[rid],
                    "passed": checked[rid] - failed[rid],
                }
                for rid in checked
            ],
        }

    def get_run(self, workspace_id: str, run_id: str) -> QualityRun:
        return self._quality.get_run(workspace_id, KIND, run_id)

    def list_runs(self, workspace_id: str, limit: int = 20) -> list[QualityRun]:
        return self._quality.list_runs(workspace_id, KIND, limit)

    # ------------------------------------------------------------------ issues
    def issues(self, workspace_id: str, run_id: str, f: IssueFilter, page: PageRequest) -> Page[Issue]:
        return self._quality.list_issues(workspace_id, run_id, f, page)

    def counts(self, workspace_id: str, run_id: str, worksheet_id: str | None) -> IssueCounts:
        self._quality.get_run(workspace_id, KIND, run_id)
        return self._quality.issue_counts(workspace_id, run_id, IssueFilter(worksheet_id=worksheet_id))

    def set_issue_status(self, workspace_id: str, issue_id: str, status: str, reason: str | None) -> Issue:
        if status not in (IssueStatus.IGNORED.value, IssueStatus.OPEN.value):
            raise ValidationFailedError("status must be ignored or open", {"field": "status"})
        if reason is not None and len(reason) > MAX_REASON:
            raise ValidationFailedError("reason too long", {"field": "reason"})
        return self._quality.set_issue_status(workspace_id, issue_id, status, reason)

    def apply_suggestion(
        self, workspace_id: str, issue_id: str, acknowledged: tuple[str, ...], expected_revision: int | None
    ) -> Operation:
        """Write the issue's suggested value as a normal edit, if the cell is still what was checked."""
        issue = self._quality.get_issue(workspace_id, issue_id)
        if issue.suggestion is None or issue.record_uid is None or issue.location.col is None:
            raise NotFoundError("issue has no suggestion", {"issueId": issue_id})
        if issue.status is not IssueStatus.OPEN:
            raise ValidationFailedError(
                "issue is not open", {"field": "status", "current": issue.status.value}
            )
        req = CellSetRequest(
            items=(
                CellSetItem(
                    issue.record_uid,
                    issue.location.col,
                    issue.suggestion,
                    base_hash=value_hash(issue.original),
                ),
            ),
            reason=f"validation:{issue.rule_type}",
            acknowledged=acknowledged,
            issue_ids=(issue.id,),
        )
        return self._ops.cell_set(workspace_id, req, expected_revision)
