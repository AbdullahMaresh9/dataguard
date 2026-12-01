"""SQLite implementation of ``QualityRepository`` (DATABASE.md §4.2-4.4).

Profiles, runs, issues and proposals are configuration/results: changing them never touches cell
data, so they do not bump the workspace revision (If-Match guards cell data only). Every state
change is audited in the same transaction.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from typing import Any, cast

from sqlalchemy import Table, bindparam, delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.entities.audit import AuditEvent
from app.domain.entities.quality import (
    CanonicalField,
    CellLocation,
    CleaningProfile,
    CleaningRuleDef,
    ColumnMapping,
    ColumnRef,
    DecisionResult,
    Decisions,
    Issue,
    IssueCounts,
    IssueFilter,
    IssueStatus,
    NewCleaningRule,
    NewIssue,
    NewProposal,
    NewValidationRule,
    Proposal,
    ProposalFilter,
    ProposalStatus,
    QualityRun,
    RuleTarget,
    RunScope,
    RunStatus,
    SemanticType,
    ValidationProfile,
    ValidationRuleDef,
)
from app.domain.errors import (
    NotFoundError,
    ProfileNameTakenError,
    RunNotReadyError,
    ValidationFailedError,
)
from app.domain.interfaces.ports import Page, PageRequest
from app.domain.rules.cleaning import value_hash
from app.domain.value_objects.cell import CellValue, cell_from_dict, cell_ref, cell_to_dict
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database.audit_store import append_audit
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.models.files import RecordRow, SourceFileRow, WorksheetRow
from app.infrastructure.database.models.quality import (
    CanonicalFieldRow,
    CleaningProfileRow,
    CleaningProposalRow,
    CleaningRuleRow,
    CleaningRunRow,
    ColumnMappingRow,
    ValidationIssueRow,
    ValidationProfileRow,
    ValidationRuleRow,
    ValidationRunRow,
)

RunRow = ValidationRunRow | CleaningRunRow
_SEVERITY_ORDER = ("critical", "warning", "info")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _cell_json(cell: CellValue | None) -> str | None:
    return None if cell is None else _dumps(cell_to_dict(cell))


def _cell(text: str | None) -> CellValue | None:
    return None if text is None else cell_from_dict(json.loads(text))


def _run_model(kind: str) -> type[ValidationRunRow] | type[CleaningRunRow]:
    if kind == "validation":
        return ValidationRunRow
    if kind == "cleaning":
        return CleaningRunRow
    raise ValueError(kind)


_DECIDE_CHUNK = 900  # under SQLite's bound-parameter limit for the IN (...) lookups


def _current_at(rec: RecordRow | None, col: int) -> CellValue | None:
    if rec is None:
        return None
    values = json.loads(rec.current_values)
    raw = values[col - 1] if 0 < col <= len(values) else None
    return cell_from_dict(raw) if raw is not None else None


def _cursor(page: PageRequest) -> int:
    if page.cursor is None:
        return 0
    try:
        return int(page.cursor)
    except ValueError as exc:
        raise ValidationFailedError("invalid cursor", {"field": "cursor"}) from exc


class SqliteQualityRepository:
    def __init__(self, db_for: Callable[[str], SqliteDatabase]) -> None:
        self._db = db_for

    # ============================================================ canonical fields + mappings
    @staticmethod
    def _field(r: CanonicalFieldRow) -> CanonicalField:
        return CanonicalField(r.id, r.key, r.label_ar, r.label_en, SemanticType(r.semantic_type))

    def list_fields(self, workspace_id: str) -> list[CanonicalField]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(select(CanonicalFieldRow).order_by(CanonicalFieldRow.key)).scalars()
            return [self._field(r) for r in rows]

    def create_field(
        self, workspace_id: str, key: str, label_ar: str, label_en: str | None, semantic_type: SemanticType
    ) -> CanonicalField:
        try:
            with self._db(workspace_id).write() as s:
                row = CanonicalFieldRow(
                    id=new_id(),
                    key=key,
                    label_ar=label_ar,
                    label_en=label_en,
                    semantic_type=semantic_type.value,
                    created_at=utc_now_iso(),
                )
                s.add(row)
                s.flush()
                append_audit(s, AuditEvent(event_type="quality.field_created", new_value=key))
                return self._field(row)
        except IntegrityError as exc:
            raise ProfileNameTakenError("field key already exists", {"key": key}) from exc

    def delete_field(self, workspace_id: str, field_id: str) -> None:
        with self._db(workspace_id).write() as s:
            row = s.get(CanonicalFieldRow, field_id)
            if row is None:
                raise NotFoundError("field not found", {"fieldId": field_id})
            s.delete(row)
            append_audit(s, AuditEvent(event_type="quality.field_deleted", old_value=row.key))

    def list_mappings(self, workspace_id: str, worksheet_id: str | None = None) -> list[ColumnMapping]:
        with self._db(workspace_id).read() as s:
            q = select(ColumnMappingRow, CanonicalFieldRow.key).join(
                CanonicalFieldRow, CanonicalFieldRow.id == ColumnMappingRow.canonical_field_id
            )
            if worksheet_id is not None:
                q = q.where(ColumnMappingRow.worksheet_id == worksheet_id)
            rows = s.execute(q.order_by(ColumnMappingRow.worksheet_id, ColumnMappingRow.col_index)).all()
            return [ColumnMapping(m.worksheet_id, m.col_index, m.canonical_field_id, key) for m, key in rows]

    def set_mappings(
        self, workspace_id: str, worksheet_id: str, mappings: Sequence[tuple[int, str, str]]
    ) -> list[ColumnMapping]:
        cols = [c for c, _f, _m in mappings]
        fields = [f for _c, f, _m in mappings]
        if len(set(cols)) != len(cols):
            raise ValidationFailedError("a column is mapped twice", {"field": "mappings"})
        if len(set(fields)) != len(fields):
            raise ValidationFailedError(
                "two columns of one sheet map to the same field", {"field": "mappings"}
            )
        with self._db(workspace_id).write() as s:
            if s.get(WorksheetRow, worksheet_id) is None:
                raise NotFoundError("worksheet not found", {"worksheetId": worksheet_id})
            known = set(
                s.execute(select(CanonicalFieldRow.id).where(CanonicalFieldRow.id.in_(fields))).scalars()
            )
            unknown = [f for f in fields if f not in known]
            if unknown:
                raise NotFoundError("field not found", {"fieldId": unknown[0]})
            s.execute(delete(ColumnMappingRow).where(ColumnMappingRow.worksheet_id == worksheet_id))
            for col, field_id, method in mappings:
                s.add(
                    ColumnMappingRow(
                        id=new_id(),
                        worksheet_id=worksheet_id,
                        col_index=col,
                        canonical_field_id=field_id,
                        method=method,
                    )
                )
            append_audit(
                s,
                AuditEvent(
                    event_type="quality.mappings_set",
                    detail={"worksheetId": worksheet_id, "count": len(mappings)},
                ),
            )
        return self.list_mappings(workspace_id, worksheet_id)

    # ============================================================ validation profiles
    @staticmethod
    def _vrule(r: ValidationRuleRow) -> ValidationRuleDef:
        column = ColumnRef(r.worksheet_id, r.col_index) if r.worksheet_id and r.col_index else None
        return ValidationRuleDef(
            id=r.id,
            rule_type=r.rule_type,
            scope=r.scope,
            target=RuleTarget(r.canonical_field_id, column),
            params=json.loads(r.params_json),
            severity=r.severity,
            enabled=bool(r.enabled),
            order=r.order_index,
        )

    def _vprofile(self, s: Session, row: ValidationProfileRow) -> ValidationProfile:
        rules = s.execute(
            select(ValidationRuleRow)
            .where(ValidationRuleRow.profile_id == row.id)
            .order_by(ValidationRuleRow.order_index, ValidationRuleRow.id)
        ).scalars()
        return ValidationProfile(
            id=row.id,
            name=row.name,
            description=row.description,
            is_default=bool(row.is_default),
            version=row.version,
            updated_at=row.updated_at,
            rules=tuple(self._vrule(r) for r in rules),
        )

    @staticmethod
    def _vrule_row(
        profile_id: str, rule: NewValidationRule, order: int, rule_id: str | None = None
    ) -> ValidationRuleRow:
        column = rule.target.column
        return ValidationRuleRow(
            id=rule_id or new_id(),
            profile_id=profile_id,
            rule_type=rule.rule_type,
            scope=rule.scope,
            canonical_field_id=rule.target.field_id,
            worksheet_id=column.worksheet_id if column else None,
            col_index=column.col if column else None,
            params_json=_dumps(rule.params),
            severity=rule.severity,
            enabled=int(rule.enabled),
            order_index=order,
        )

    @staticmethod
    def _active_profile(s: Session, model: Any, profile_id: str) -> Any:
        row = s.get(model, profile_id)
        if row is None or row.archived:
            raise NotFoundError("profile not found", {"profileId": profile_id})
        return row

    @staticmethod
    def _touch(row: Any, s: Session, model: Any) -> None:
        row.version += 1
        row.updated_at = utc_now_iso()
        if row.is_default:
            s.execute(update(model).where(model.id != row.id).values(is_default=0))

    def list_validation_profiles(self, workspace_id: str) -> list[ValidationProfile]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(ValidationProfileRow)
                .where(ValidationProfileRow.archived == 0)
                .order_by(ValidationProfileRow.is_default.desc(), ValidationProfileRow.name)
            ).scalars()
            return [self._vprofile(s, r) for r in rows]

    def get_validation_profile(self, workspace_id: str, profile_id: str) -> ValidationProfile:
        with self._db(workspace_id).read() as s:
            return self._vprofile(s, self._active_profile(s, ValidationProfileRow, profile_id))

    def create_validation_profile(
        self,
        workspace_id: str,
        name: str,
        description: str | None,
        is_default: bool,
        rules: Sequence[NewValidationRule],
    ) -> ValidationProfile:
        try:
            with self._db(workspace_id).write() as s:
                row = ValidationProfileRow(
                    id=new_id(),
                    name=name,
                    description=description,
                    is_default=int(is_default),
                    archived=0,
                    version=0,
                    updated_at=utc_now_iso(),
                )
                s.add(row)
                s.flush()
                for order, rule in enumerate(rules, start=1):
                    s.add(self._vrule_row(row.id, rule, order))
                self._touch(row, s, ValidationProfileRow)
                s.flush()
                append_audit(s, AuditEvent(event_type="validation.profile_created", new_value=name))
                return self._vprofile(s, row)
        except IntegrityError as exc:
            raise ProfileNameTakenError("profile name already exists", {"name": name}) from exc

    def update_validation_profile(
        self, workspace_id: str, profile_id: str, name: str, description: str | None, is_default: bool
    ) -> ValidationProfile:
        try:
            with self._db(workspace_id).write() as s:
                row = self._active_profile(s, ValidationProfileRow, profile_id)
                old = row.name
                row.name, row.description, row.is_default = name, description, int(is_default)
                self._touch(row, s, ValidationProfileRow)
                s.flush()
                append_audit(
                    s, AuditEvent(event_type="validation.profile_updated", old_value=old, new_value=name)
                )
                return self._vprofile(s, row)
        except IntegrityError as exc:
            raise ProfileNameTakenError("profile name already exists", {"name": name}) from exc

    def delete_validation_profile(self, workspace_id: str, profile_id: str) -> bool:
        return self._delete_profile(
            workspace_id, profile_id, ValidationProfileRow, ValidationRunRow, "validation"
        )

    def _delete_profile(
        self, workspace_id: str, profile_id: str, model: Any, run_model: Any, kind: str
    ) -> bool:
        with self._db(workspace_id).write() as s:
            row = self._active_profile(s, model, profile_id)
            runs = s.execute(
                select(func.count()).select_from(run_model).where(run_model.profile_id == profile_id)
            ).scalar_one()
            if runs:  # keep the runs explainable: archive (name freed with a suffix)
                row.archived = 1
                row.is_default = 0
                row.name = f"{row.name} ~{row.id[-6:]}"
            else:
                s.delete(row)
            append_audit(
                s,
                AuditEvent(
                    event_type=f"{kind}.profile_deleted", old_value=row.name, detail={"archived": bool(runs)}
                ),
            )
            return not runs

    def _rule_profile(self, s: Session, rule_id: str) -> tuple[ValidationRuleRow, ValidationProfileRow]:
        rule = s.get(ValidationRuleRow, rule_id)
        if rule is None:
            raise NotFoundError("rule not found", {"ruleId": rule_id})
        return rule, self._active_profile(s, ValidationProfileRow, rule.profile_id)

    def add_validation_rule(
        self, workspace_id: str, profile_id: str, rule: NewValidationRule
    ) -> ValidationProfile:
        with self._db(workspace_id).write() as s:
            row = self._active_profile(s, ValidationProfileRow, profile_id)
            last = s.execute(
                select(func.max(ValidationRuleRow.order_index)).where(
                    ValidationRuleRow.profile_id == profile_id
                )
            ).scalar_one()
            s.add(self._vrule_row(profile_id, rule, (last or 0) + 1))
            self._touch(row, s, ValidationProfileRow)
            s.flush()
            append_audit(
                s,
                AuditEvent(
                    event_type="validation.rule_added", new_value=rule.rule_type, detail={"profile": row.name}
                ),
            )
            return self._vprofile(s, row)

    def update_validation_rule(
        self, workspace_id: str, rule_id: str, rule: NewValidationRule
    ) -> ValidationProfile:
        with self._db(workspace_id).write() as s:
            old, profile = self._rule_profile(s, rule_id)
            order = old.order_index
            s.delete(old)
            s.flush()
            s.add(self._vrule_row(profile.id, rule, order, rule_id))
            self._touch(profile, s, ValidationProfileRow)
            s.flush()
            append_audit(
                s,
                AuditEvent(
                    event_type="validation.rule_updated",
                    new_value=rule.rule_type,
                    detail={"profile": profile.name},
                ),
            )
            return self._vprofile(s, profile)

    def delete_validation_rule(self, workspace_id: str, rule_id: str) -> ValidationProfile:
        with self._db(workspace_id).write() as s:
            rule, profile = self._rule_profile(s, rule_id)
            s.delete(rule)
            self._touch(profile, s, ValidationProfileRow)
            s.flush()
            append_audit(
                s,
                AuditEvent(
                    event_type="validation.rule_deleted",
                    old_value=rule.rule_type,
                    detail={"profile": profile.name},
                ),
            )
            return self._vprofile(s, profile)

    # ============================================================ cleaning profiles
    def _cprofile(self, s: Session, row: CleaningProfileRow) -> CleaningProfile:
        rules = s.execute(
            select(CleaningRuleRow)
            .where(CleaningRuleRow.profile_id == row.id)
            .order_by(CleaningRuleRow.order_index, CleaningRuleRow.id)
        ).scalars()
        out: list[CleaningRuleDef] = []
        for r in rules:
            targets = tuple(RuleTarget.from_dict(t) for t in json.loads(r.target_json))
            out.append(
                CleaningRuleDef(
                    r.id, r.rule_type, targets, json.loads(r.params_json), bool(r.enabled), r.order_index
                )
            )
        return CleaningProfile(
            id=row.id,
            name=row.name,
            description=row.description,
            is_default=bool(row.is_default),
            version=row.version,
            updated_at=row.updated_at,
            rules=tuple(out),
        )

    @staticmethod
    def _crules(s: Session, profile_id: str, rules: Sequence[NewCleaningRule]) -> None:
        s.execute(delete(CleaningRuleRow).where(CleaningRuleRow.profile_id == profile_id))
        for order, rule in enumerate(rules, start=1):
            targets = [d for d in (t.to_dict() for t in rule.targets) if d is not None]
            s.add(
                CleaningRuleRow(
                    id=new_id(),
                    profile_id=profile_id,
                    rule_type=rule.rule_type,
                    target_json=_dumps(targets),
                    params_json=_dumps(rule.params),
                    enabled=int(rule.enabled),
                    order_index=order,
                )
            )

    def list_cleaning_profiles(self, workspace_id: str) -> list[CleaningProfile]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(CleaningProfileRow)
                .where(CleaningProfileRow.archived == 0)
                .order_by(CleaningProfileRow.is_default.desc(), CleaningProfileRow.name)
            ).scalars()
            return [self._cprofile(s, r) for r in rows]

    def get_cleaning_profile(self, workspace_id: str, profile_id: str) -> CleaningProfile:
        with self._db(workspace_id).read() as s:
            return self._cprofile(s, self._active_profile(s, CleaningProfileRow, profile_id))

    def create_cleaning_profile(
        self,
        workspace_id: str,
        name: str,
        description: str | None,
        is_default: bool,
        rules: Sequence[NewCleaningRule],
    ) -> CleaningProfile:
        try:
            with self._db(workspace_id).write() as s:
                row = CleaningProfileRow(
                    id=new_id(),
                    name=name,
                    description=description,
                    is_default=int(is_default),
                    archived=0,
                    version=0,
                    updated_at=utc_now_iso(),
                )
                s.add(row)
                s.flush()
                self._crules(s, row.id, rules)
                self._touch(row, s, CleaningProfileRow)
                s.flush()
                append_audit(s, AuditEvent(event_type="cleaning.profile_created", new_value=name))
                return self._cprofile(s, row)
        except IntegrityError as exc:
            raise ProfileNameTakenError("profile name already exists", {"name": name}) from exc

    def update_cleaning_profile(
        self,
        workspace_id: str,
        profile_id: str,
        name: str,
        description: str | None,
        is_default: bool,
        rules: Sequence[NewCleaningRule] | None,
    ) -> CleaningProfile:
        try:
            with self._db(workspace_id).write() as s:
                row = self._active_profile(s, CleaningProfileRow, profile_id)
                old = row.name
                row.name, row.description, row.is_default = name, description, int(is_default)
                if rules is not None:
                    self._crules(s, row.id, rules)
                self._touch(row, s, CleaningProfileRow)
                s.flush()
                append_audit(
                    s, AuditEvent(event_type="cleaning.profile_updated", old_value=old, new_value=name)
                )
                return self._cprofile(s, row)
        except IntegrityError as exc:
            raise ProfileNameTakenError("profile name already exists", {"name": name}) from exc

    def delete_cleaning_profile(self, workspace_id: str, profile_id: str) -> bool:
        return self._delete_profile(workspace_id, profile_id, CleaningProfileRow, CleaningRunRow, "cleaning")

    # ============================================================ runs
    @staticmethod
    def _run(kind: str, r: RunRow) -> QualityRun:
        snapshot = json.loads(r.profile_snapshot_json)
        scope = json.loads(r.scope_json)
        return QualityRun(
            id=r.id,
            kind=kind,
            profile_id=r.profile_id,
            profile_name=str(snapshot.get("name", "")),
            status=RunStatus(r.status),
            job_id=r.job_id,
            scope=RunScope(tuple(scope.get("fileIds", [])), tuple(scope.get("worksheetIds", []))),
            stats=json.loads(r.stats_json),
            started_at=r.started_at,
            finished_at=r.finished_at,
        )

    def _run_row(self, s: Session, kind: str, run_id: str) -> RunRow:
        row = cast("RunRow | None", s.get(_run_model(kind), run_id))
        if row is None:
            raise NotFoundError("run not found", {"runId": run_id})
        return row

    def create_run(
        self, workspace_id: str, kind: str, profile_id: str | None, snapshot: dict[str, Any], scope: RunScope
    ) -> QualityRun:
        model = _run_model(kind)
        with self._db(workspace_id).write() as s:
            row = model(
                id=new_id(),
                profile_id=profile_id,
                profile_snapshot_json=_dumps(snapshot),
                scope_json=_dumps(
                    {"fileIds": list(scope.file_ids), "worksheetIds": list(scope.worksheet_ids)}
                ),
                job_id=None,
                status=RunStatus.QUEUED.value,
                stats_json="{}",
                started_at=utc_now_iso(),
                finished_at=None,
            )
            s.add(row)
            s.flush()
            append_audit(
                s,
                AuditEvent(
                    event_type=f"{kind}.run_started",
                    new_value=str(snapshot.get("name", "")),
                    detail={"runId": row.id, "worksheets": len(scope.worksheet_ids)},
                ),
            )
            return self._run(kind, row)

    def set_run_job(self, workspace_id: str, kind: str, run_id: str, job_id: str) -> None:
        with self._db(workspace_id).write() as s:
            self._run_row(s, kind, run_id).job_id = job_id

    def start_run(self, workspace_id: str, kind: str, run_id: str) -> None:
        with self._db(workspace_id).write() as s:
            self._run_row(s, kind, run_id).status = RunStatus.RUNNING.value

    def finish_run(
        self, workspace_id: str, kind: str, run_id: str, status: RunStatus, stats: dict[str, Any]
    ) -> QualityRun:
        model = _run_model(kind)
        with self._db(workspace_id).write() as s:
            row = self._run_row(s, kind, run_id)
            row.status = status.value
            row.stats_json = _dumps(stats)
            row.finished_at = utc_now_iso()
            if status is RunStatus.COMPLETED:
                mine = set(json.loads(row.scope_json).get("worksheetIds", []))
                older: Any = s.execute(
                    select(model).where(model.status == RunStatus.COMPLETED.value, model.id != run_id)
                ).scalars()
                for other in cast("Sequence[RunRow]", older):
                    if set(json.loads(other.scope_json).get("worksheetIds", [])) <= mine:
                        other.status = RunStatus.SUPERSEDED.value
                        if kind == "validation":
                            s.execute(
                                update(ValidationIssueRow)
                                .where(
                                    ValidationIssueRow.run_id == other.id, ValidationIssueRow.status == "open"
                                )
                                .values(status=IssueStatus.SUPERSEDED.value)
                            )
            append_audit(
                s,
                AuditEvent(
                    event_type=f"{kind}.run_finished",
                    new_value=status.value,
                    detail={"runId": run_id, **{k: v for k, v in stats.items() if isinstance(v, int | str)}},
                ),
            )
            return self._run(kind, row)

    def get_run(self, workspace_id: str, kind: str, run_id: str) -> QualityRun:
        with self._db(workspace_id).read() as s:
            return self._run(kind, self._run_row(s, kind, run_id))

    def list_runs(self, workspace_id: str, kind: str, limit: int) -> list[QualityRun]:
        model = _run_model(kind)
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(model).order_by(model.started_at.desc(), model.id.desc()).limit(limit)
            ).scalars()
            return [self._run(kind, cast("RunRow", r)) for r in rows]

    # ============================================================ issues
    def add_issues(self, workspace_id: str, run_id: str, issues: Sequence[NewIssue]) -> None:
        if not issues:
            return
        with self._db(workspace_id).write() as s:
            seq = s.execute(
                select(func.coalesce(func.max(ValidationIssueRow.seq), 0)).where(
                    ValidationIssueRow.run_id == run_id
                )
            ).scalar_one()
            payload = []
            for n, it in enumerate(issues, start=seq + 1):
                payload.append(
                    {
                        "id": new_id(),
                        "run_id": run_id,
                        "seq": n,
                        "rule_id": it.rule_id,
                        "rule_type": it.rule_type,
                        "severity": it.severity,
                        "source_file_id": it.file_id,
                        "worksheet_id": it.worksheet_id,
                        "record_uid": it.record_uid,
                        "cell_ref": cell_ref(it.row, it.col) if it.row and it.col else None,
                        "row_num": it.row,
                        "col_num": it.col,
                        "original_value": _cell_json(it.original),
                        "explanation_key": it.key,
                        "explanation_params_json": _dumps(it.params) if it.params else None,
                        "suggested_value": _cell_json(it.suggestion),
                        "status": IssueStatus.OPEN.value,
                        "status_reason": None,
                        "resolved_by_op_id": None,
                    }
                )
            s.execute(insert(ValidationIssueRow), payload)

    @staticmethod
    def _issue_query(run_id: str, f: IssueFilter) -> Any:
        q: Any = (
            select(ValidationIssueRow, WorksheetRow.original_name, RecordRow)
            .join(WorksheetRow, WorksheetRow.id == ValidationIssueRow.worksheet_id)
            .outerjoin(RecordRow, RecordRow.uid == ValidationIssueRow.record_uid)
            .where(ValidationIssueRow.run_id == run_id)
        )
        if f.severity:
            q = q.where(ValidationIssueRow.severity == f.severity)
        if f.status:
            q = q.where(ValidationIssueRow.status == f.status)
        if f.worksheet_id:
            q = q.where(ValidationIssueRow.worksheet_id == f.worksheet_id)
        if f.rule_id:
            q = q.where(ValidationIssueRow.rule_id == f.rule_id)
        return q

    @staticmethod
    def _issue(r: ValidationIssueRow, sheet_name: str, rec: RecordRow | None) -> Issue:
        original = _cell(r.original_value)
        changed = False
        if r.col_num is not None and rec is not None:
            changed = value_hash(_current_at(rec, r.col_num)) != value_hash(original)
        return Issue(
            id=r.id,
            run_id=r.run_id,
            rule_id=r.rule_id,
            rule_type=r.rule_type,
            severity=r.severity,
            location=CellLocation(
                r.source_file_id, r.worksheet_id, sheet_name, r.row_num, r.col_num, r.cell_ref
            ),
            record_uid=r.record_uid,
            original=original,
            key=r.explanation_key,
            params=json.loads(r.explanation_params_json) if r.explanation_params_json else {},
            suggestion=_cell(r.suggested_value),
            status=IssueStatus(r.status),
            status_reason=r.status_reason,
            changed_since_run=changed,
        )

    def list_issues(self, workspace_id: str, run_id: str, f: IssueFilter, page: PageRequest) -> Page[Issue]:
        after = _cursor(page)
        with self._db(workspace_id).read() as s:
            self._run_row(s, "validation", run_id)
            rows = s.execute(
                self._issue_query(run_id, f)
                .where(ValidationIssueRow.seq > after)
                .order_by(ValidationIssueRow.seq)
                .limit(page.limit + 1)
            ).all()
            items = [self._issue(r, name, rec) for r, name, rec in rows[: page.limit]]
            more = len(rows) > page.limit
            return Page(items=items, next_cursor=str(rows[page.limit - 1][0].seq) if more else None)

    def issue_counts(self, workspace_id: str, run_id: str, f: IssueFilter) -> IssueCounts:
        with self._db(workspace_id).read() as s:
            base = select(ValidationIssueRow.id).where(ValidationIssueRow.run_id == run_id)
            if f.worksheet_id:
                base = base.where(ValidationIssueRow.worksheet_id == f.worksheet_id)
            sub = base.subquery()

            def count_by(col: Any) -> dict[str, int]:
                rows = s.execute(
                    select(col, func.count()).where(ValidationIssueRow.id.in_(select(sub.c.id))).group_by(col)
                ).all()
                return {str(k): int(v) for k, v in rows}

            return IssueCounts(
                by_severity=count_by(ValidationIssueRow.severity),
                by_status=count_by(ValidationIssueRow.status),
                by_rule=count_by(ValidationIssueRow.rule_id),
            )

    def get_issue(self, workspace_id: str, issue_id: str) -> Issue:
        with self._db(workspace_id).read() as s:
            row = s.execute(
                select(ValidationIssueRow, WorksheetRow.original_name, RecordRow)
                .join(WorksheetRow, WorksheetRow.id == ValidationIssueRow.worksheet_id)
                .outerjoin(RecordRow, RecordRow.uid == ValidationIssueRow.record_uid)
                .where(ValidationIssueRow.id == issue_id)
            ).first()
            if row is None:
                raise NotFoundError("issue not found", {"issueId": issue_id})
            return self._issue(row[0], row[1], row[2])

    def set_issue_status(self, workspace_id: str, issue_id: str, status: str, reason: str | None) -> Issue:
        with self._db(workspace_id).write() as s:
            row = s.get(ValidationIssueRow, issue_id)
            if row is None:
                raise NotFoundError("issue not found", {"issueId": issue_id})
            if row.status not in (IssueStatus.OPEN.value, IssueStatus.IGNORED.value):
                raise ValidationFailedError("issue is not open", {"field": "status", "current": row.status})
            old = row.status
            row.status, row.status_reason = status, reason
            append_audit(
                s,
                AuditEvent(
                    event_type="validation.issue_status",
                    source_file_id=row.source_file_id,
                    location=row.cell_ref,
                    old_value=old,
                    new_value=status,
                    reason=reason,
                    detail={"issueId": issue_id},
                ),
            )
        return self.get_issue(workspace_id, issue_id)

    # ============================================================ proposals
    def add_proposals(self, workspace_id: str, run_id: str, proposals: Sequence[NewProposal]) -> None:
        if not proposals:
            return
        with self._db(workspace_id).write() as s:
            seq = s.execute(
                select(func.coalesce(func.max(CleaningProposalRow.seq), 0)).where(
                    CleaningProposalRow.run_id == run_id
                )
            ).scalar_one()
            payload = [
                {
                    "id": new_id(),
                    "run_id": run_id,
                    "seq": n,
                    "source_file_id": p.file_id,
                    "worksheet_id": p.worksheet_id,
                    "record_uid": p.record_uid,
                    "row_num": p.row,
                    "col_index": p.col,
                    "cell_ref": cell_ref(p.row, p.col),
                    "original_value": _cell_json(p.original),
                    "base_value_hash": value_hash(p.original),
                    "proposed_value": _cell_json(p.proposed),
                    "applied_rules_json": _dumps(list(p.applied_rules)),
                    "status": ProposalStatus.PROPOSED.value,
                    "operation_id": None,
                    "decided_at": None,
                }
                for n, p in enumerate(proposals, start=seq + 1)
            ]
            s.execute(insert(CleaningProposalRow), payload)

    @staticmethod
    def _proposal_query(run_id: str, f: ProposalFilter) -> Any:
        q: Any = (
            select(CleaningProposalRow, WorksheetRow.original_name, RecordRow)
            .join(WorksheetRow, WorksheetRow.id == CleaningProposalRow.worksheet_id)
            .outerjoin(RecordRow, RecordRow.uid == CleaningProposalRow.record_uid)
            .where(CleaningProposalRow.run_id == run_id)
        )
        return SqliteQualityRepository._proposal_filter(q, f)

    @staticmethod
    def _proposal_filter(q: Any, f: ProposalFilter) -> Any:
        if f.status:
            q = q.where(CleaningProposalRow.status == f.status)
        if f.worksheet_id:
            q = q.where(CleaningProposalRow.worksheet_id == f.worksheet_id)
        if f.file_id:
            q = q.where(CleaningProposalRow.source_file_id == f.file_id)
        if f.rule_type:  # applied_rules_json is a JSON array of rule types
            q = q.where(CleaningProposalRow.applied_rules_json.like(f'%"{f.rule_type}"%'))
        return q

    @staticmethod
    def _proposal(r: CleaningProposalRow, sheet_name: str, rec: RecordRow | None) -> Proposal:
        status = ProposalStatus(r.status)
        if status in (ProposalStatus.PROPOSED, ProposalStatus.APPROVED) and (
            rec is None or value_hash(_current_at(rec, r.col_index)) != r.base_value_hash
        ):
            status = ProposalStatus.STALE  # shown as stale at once; persisted on the next decision
        original = _cell(r.original_value)
        proposed = _cell(r.proposed_value)
        assert original is not None and proposed is not None
        return Proposal(
            id=r.id,
            run_id=r.run_id,
            location=CellLocation(
                r.source_file_id, r.worksheet_id, sheet_name, r.row_num, r.col_index, r.cell_ref
            ),
            record_uid=r.record_uid,
            original=original,
            proposed=proposed,
            applied_rules=tuple(json.loads(r.applied_rules_json)),
            status=status,
            operation_id=r.operation_id,
        )

    def list_proposals(
        self, workspace_id: str, run_id: str, f: ProposalFilter, page: PageRequest
    ) -> Page[Proposal]:
        after = _cursor(page)
        with self._db(workspace_id).read() as s:
            self._run_row(s, "cleaning", run_id)
            rows = s.execute(
                self._proposal_query(run_id, f)
                .where(CleaningProposalRow.seq > after)
                .order_by(CleaningProposalRow.seq)
                .limit(page.limit + 1)
            ).all()
            items = [self._proposal(r, name, rec) for r, name, rec in rows[: page.limit]]
            more = len(rows) > page.limit
            return Page(items=items, next_cursor=str(rows[page.limit - 1][0].seq) if more else None)

    def proposal_counts(self, workspace_id: str, run_id: str) -> dict[str, Any]:
        with self._db(workspace_id).read() as s:
            by_status = {
                str(k): int(v)
                for k, v in s.execute(
                    select(CleaningProposalRow.status, func.count())
                    .where(CleaningProposalRow.run_id == run_id)
                    .group_by(CleaningProposalRow.status)
                ).all()
            }
            by_rule: dict[str, int] = {}
            for rules_json, n in s.execute(
                select(CleaningProposalRow.applied_rules_json, func.count())
                .where(CleaningProposalRow.run_id == run_id)
                .group_by(CleaningProposalRow.applied_rules_json)
            ).all():
                for rule in json.loads(rules_json):
                    by_rule[rule] = by_rule.get(rule, 0) + int(n)
            return {"byStatus": by_status, "byRule": by_rule}

    def decide(self, workspace_id: str, run_id: str, decisions: Decisions) -> DecisionResult:
        now = utc_now_iso()
        changed = stale = 0
        with self._db(workspace_id).write() as s:
            run = self._run_row(s, "cleaning", run_id)
            if run.status != RunStatus.COMPLETED.value:
                raise RunNotReadyError("run is not completed", {"runId": run_id, "status": run.status})
            open_states = (
                ProposalStatus.PROPOSED.value,
                ProposalStatus.APPROVED.value,
                ProposalStatus.REJECTED.value,
            )

            def select_open(ids: Sequence[str] | None, bulk: ProposalFilter | None) -> Any:
                q = select(
                    CleaningProposalRow.id,
                    CleaningProposalRow.seq,
                    CleaningProposalRow.record_uid,
                    CleaningProposalRow.col_index,
                    CleaningProposalRow.base_value_hash,
                    CleaningProposalRow.status,
                ).where(CleaningProposalRow.run_id == run_id, CleaningProposalRow.status.in_(open_states))
                if bulk is not None:
                    q = self._proposal_filter(
                        q, ProposalFilter(None, bulk.rule_type, bulk.worksheet_id, bulk.file_id)
                    )
                    if bulk.status:
                        q = q.where(CleaningProposalRow.status == bulk.status)
                elif ids is not None:
                    q = q.where(CleaningProposalRow.id.in_(list(ids)))
                return q

            def batches(ids: Sequence[str], bulk: ProposalFilter | None) -> Iterator[list[Any]]:
                """Matching open proposals in keyset-paged chunks (an "all" decision may cover 200k)."""
                if bulk is None and not ids:
                    return
                if bulk is None:
                    for k in range(0, len(ids), _DECIDE_CHUNK):
                        yield list(s.execute(select_open(ids[k : k + _DECIDE_CHUNK], None)).all())
                    return
                last = 0
                while rows := list(
                    s.execute(
                        select_open(None, bulk)
                        .where(CleaningProposalRow.seq > last)
                        .order_by(CleaningProposalRow.seq)
                        .limit(_DECIDE_CHUNK)
                    ).all()
                ):
                    last = rows[-1].seq
                    yield rows

            def set_status(updates: list[dict[str, Any]]) -> None:
                if updates:
                    table = cast("Table", CleaningProposalRow.__table__)  # Core executemany, not ORM bulk
                    s.execute(
                        update(table)
                        .where(table.c.id == bindparam("pid"))
                        .values(status=bindparam("new_status"), decided_at=bindparam("at")),
                        updates,
                    )

            # Decisions apply in order approve -> reject -> reset (a later one wins for the same row).
            # Rows are streamed by seq and the loaded records are dropped per chunk, so memory stays flat.
            approved_n = rejected_n = reset_n = 0
            for chunk in [*batches(decisions.approve, None), *batches((), decisions.approve_all)]:
                approved_n += len(chunk)
                recs = {
                    r.uid: r
                    for r in s.execute(
                        select(RecordRow).where(RecordRow.uid.in_(list({p.record_uid for p in chunk})))
                    ).scalars()
                }
                ups: list[dict[str, Any]] = []
                for p in chunk:
                    if value_hash(_current_at(recs.get(p.record_uid), p.col_index)) != p.base_value_hash:
                        ups.append({"pid": p.id, "new_status": ProposalStatus.STALE.value, "at": now})
                        stale += 1
                    elif p.status != ProposalStatus.APPROVED.value:
                        ups.append({"pid": p.id, "new_status": ProposalStatus.APPROVED.value, "at": now})
                        changed += 1
                set_status(ups)
                s.expunge_all()
            for chunk in [*batches(decisions.reject, None), *batches((), decisions.reject_all)]:
                rejected_n += len(chunk)
                ups = [
                    {"pid": p.id, "new_status": ProposalStatus.REJECTED.value, "at": now}
                    for p in chunk
                    if p.status != ProposalStatus.REJECTED.value
                ]
                changed += len(ups)
                set_status(ups)
            for chunk in batches(decisions.reset, None):
                reset_n += len(chunk)
                ups = [
                    {"pid": p.id, "new_status": ProposalStatus.PROPOSED.value, "at": None}
                    for p in chunk
                    if p.status != ProposalStatus.PROPOSED.value
                ]
                changed += len(ups)
                set_status(ups)
            append_audit(
                s,
                AuditEvent(
                    event_type="cleaning.decisions",
                    detail={
                        "runId": run_id,
                        "approved": approved_n - stale,
                        "rejected": rejected_n,
                        "reset": reset_n,
                        "stale": stale,
                    },
                ),
            )
        counts = self.proposal_counts(workspace_id, run_id)["byStatus"]
        return DecisionResult(changed=changed, stale=stale, counts=counts)

    def approved_proposals(
        self, workspace_id: str, run_id: str, ids: Sequence[str] | None, file_id: str | None, limit: int
    ) -> tuple[list[Proposal], int]:
        with self._db(workspace_id).read() as s:
            run = self._run_row(s, "cleaning", run_id)
            if run.status != RunStatus.COMPLETED.value:
                raise RunNotReadyError("run is not completed", {"runId": run_id, "status": run.status})
            base = self._proposal_query(run_id, ProposalFilter(status=ProposalStatus.APPROVED.value)).join(
                SourceFileRow, SourceFileRow.id == CleaningProposalRow.source_file_id
            )
            if ids is not None:
                base = base.where(CleaningProposalRow.id.in_(list(ids)))
            if file_id is None:
                first = s.execute(base.order_by(CleaningProposalRow.seq).limit(1)).first()
                if first is None:
                    return [], 0
                file_id = first[0].source_file_id
            rows = s.execute(
                base.where(CleaningProposalRow.source_file_id == file_id)
                .order_by(CleaningProposalRow.seq)
                .limit(limit)
            ).all()
            total = s.execute(
                select(func.count())
                .select_from(CleaningProposalRow)
                .where(
                    CleaningProposalRow.run_id == run_id,
                    CleaningProposalRow.status == ProposalStatus.APPROVED.value,
                )
            ).scalar_one()
            return [self._proposal(r, name, rec) for r, name, rec in rows], max(0, int(total) - len(rows))

    def mark_stale(self, workspace_id: str, proposal_ids: Sequence[str]) -> None:
        if not proposal_ids:
            return
        with self._db(workspace_id).write() as s:
            s.execute(
                update(CleaningProposalRow)
                .where(
                    CleaningProposalRow.id.in_(list(proposal_ids)),
                    CleaningProposalRow.status.in_(
                        (ProposalStatus.PROPOSED.value, ProposalStatus.APPROVED.value)
                    ),
                )
                .values(status=ProposalStatus.STALE.value, decided_at=utc_now_iso())
            )
