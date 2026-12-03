"""SQLite implementation of ``MatchingRepository`` (DATABASE.md §4.5).

Profiles, runs, groups and decisions never touch cell data: they do not bump the workspace
revision and never create operations (test L). Every change is audited in the same transaction.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.entities.audit import AuditEvent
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
    RecordValues,
    Side,
    TemplateField,
)
from app.domain.entities.quality import RunStatus
from app.domain.errors import (
    ConcurrencyConflictError,
    NotFoundError,
    ProfileNameTakenError,
    RunNotReadyError,
    ValidationFailedError,
)
from app.domain.interfaces.ports import Page, PageRequest
from app.domain.rules.matching import (
    Blocking,
    Comparator,
    ConflictPolicy,
    FieldRole,
    GroupType,
    MatchClass,
    MatchField,
    MissingPolicy,
    Normalization,
    Thresholds,
)
from app.domain.value_objects.cell import cell_from_dict
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database.audit_store import append_audit
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.models.files import (
    OperationItemRow,
    OperationRow,
    RecordRow,
    StructureEditRow,
    WorksheetRow,
)
from app.infrastructure.database.models.matching import (
    MatchCandidateRow,
    MatchGroupRow,
    MatchingProfileRow,
    MatchingRuleRow,
    MatchingRunRow,
    MatchingTemplateRow,
    ReconciliationItemRow,
    ReconciliationSessionRow,
)
from app.infrastructure.database.reconciliation_links import record_decision

_CHUNK = 900  # IN (...) lookups under SQLite's bound-parameter limit
_INSERT_BATCH = 5_000


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _cursor(page: PageRequest) -> int:
    if page.cursor is None:
        return 0
    try:
        return int(page.cursor)
    except ValueError as exc:
        raise ValidationFailedError("invalid cursor", {"field": "cursor"}) from exc


def _own_ops(s: Session, run_id: str) -> set[str]:
    """Operations that came from this run's own decisions (merges, reconciliation)."""
    ops = set(
        s.execute(
            select(MatchGroupRow.decision_op_id).where(
                MatchGroupRow.run_id == run_id, MatchGroupRow.decision_op_id.is_not(None)
            )
        ).scalars()
    )
    ops |= set(
        s.execute(
            select(ReconciliationItemRow.operation_id)
            .join(ReconciliationSessionRow, ReconciliationSessionRow.id == ReconciliationItemRow.session_id)
            .where(ReconciliationSessionRow.run_id == run_id, ReconciliationItemRow.operation_id.is_not(None))
        ).scalars()
    )
    return {o for o in ops if o}


def _run_sheet_ids(row: MatchingRunRow) -> list[str]:
    snap = json.loads(row.profile_snapshot_json)
    return [w for w in (snap.get("sourceWorksheetId"), snap.get("targetWorksheetId")) if w]


def _edits_after(s: Session, row: MatchingRunRow, uids: Sequence[str] | None = None) -> Any:
    q = (
        select(OperationItemRow.record_uid)
        .join(OperationRow, OperationRow.id == OperationItemRow.operation_id)
        .where(
            OperationItemRow.worksheet_id.in_(_run_sheet_ids(row)),
            OperationItemRow.status.in_(("applied", "committed")),
            OperationRow.created_at > (row.finished_at or row.started_at),
        )
    )
    own = _own_ops(s, row.id)
    if own:
        q = q.where(OperationItemRow.operation_id.not_in(own))
    if uids is not None:
        q = q.where(OperationItemRow.record_uid.in_(list(uids)))
    return q


def _stale_reasons(s: Session, row: MatchingRunRow) -> tuple[str, ...]:
    if row.status != RunStatus.COMPLETED.value or row.finished_at is None:
        return ()
    reasons: list[str] = []
    if s.execute(_edits_after(s, row).limit(1)).first() is not None:
        reasons.append("edited")
    moved = s.execute(
        select(StructureEditRow.id)
        .where(
            StructureEditRow.worksheet_id.in_(_run_sheet_ids(row)),
            StructureEditRow.status == "applied",
            StructureEditRow.created_at > row.finished_at,
        )
        .limit(1)
    ).first()
    if moved is not None:
        reasons.append("structure")
    return tuple(reasons)


def _template(r: MatchingTemplateRow) -> MatchingTemplate:
    return MatchingTemplate(
        id=r.id,
        name=r.name,
        purpose=r.purpose,
        fields=tuple(
            TemplateField(str(f["sourceHeader"]), str(f["targetHeader"]), dict(f.get("settings", {})))
            for f in json.loads(r.fields_json)
        ),
        settings=json.loads(r.settings_json),
        source_profile_id=r.source_profile_id,
        use_count=r.use_count,
        updated_at=r.updated_at,
    )


class SqliteMatchingRepository:
    def __init__(self, db_for: Callable[[str], SqliteDatabase]) -> None:
        self._db = db_for

    # ============================================================ profiles
    @staticmethod
    def _field(r: MatchingRuleRow) -> MatchField:
        params = json.loads(r.params_json)
        return MatchField(
            source_col=r.source_col,
            target_col=r.target_col,
            comparator=Comparator(r.comparator),
            weight=r.weight,
            role=FieldRole(r.role),
            required=bool(r.required),
            field_threshold=r.field_threshold,
            normalization=Normalization.from_dict(json.loads(r.normalization_json)),
            missing_policy=MissingPolicy(r.missing_policy) if r.missing_policy else None,
            conflict_policy=ConflictPolicy(r.conflict_policy),
            tolerance=float(params.get("tolerance", 0.0)),
            id=r.id,
        )

    def _profile(self, s: Session, row: MatchingProfileRow) -> MatchingProfile:
        rules = s.execute(
            select(MatchingRuleRow)
            .where(MatchingRuleRow.profile_id == row.id)
            .order_by(MatchingRuleRow.order_index)
        ).scalars()
        return MatchingProfile(
            id=row.id,
            name=row.name,
            description=row.description,
            purpose=row.purpose,
            source_worksheet_id=row.source_worksheet_id,
            target_worksheet_id=row.target_worksheet_id,
            fields=tuple(self._field(r) for r in rules),
            thresholds=Thresholds.from_dict(json.loads(row.thresholds_json)),
            blocking=Blocking.from_dict(json.loads(row.blocking_json)),
            missing_policy=MissingPolicy(row.missing_value_policy),
            version=row.version,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _active(s: Session, profile_id: str) -> MatchingProfileRow:
        row = s.get(MatchingProfileRow, profile_id)
        if row is None or row.archived:
            raise NotFoundError("profile not found", {"profileId": profile_id})
        return row

    @staticmethod
    def _write_rules(s: Session, profile_id: str, fields: Sequence[MatchField]) -> None:
        for order, f in enumerate(fields, start=1):
            s.add(
                MatchingRuleRow(
                    id=new_id(),
                    profile_id=profile_id,
                    source_col=f.source_col,
                    target_col=f.target_col,
                    role=f.role.value,
                    comparator=f.comparator.value,
                    weight=f.weight,
                    required=int(f.required),
                    field_threshold=f.field_threshold,
                    normalization_json=_dumps(f.normalization.to_dict()),
                    missing_policy=f.missing_policy.value if f.missing_policy else None,
                    conflict_policy=f.conflict_policy.value,
                    params_json=_dumps({"tolerance": f.tolerance} if f.tolerance else {}),
                    order_index=order,
                )
            )

    @staticmethod
    def _apply(row: MatchingProfileRow, data: ProfileInput) -> None:
        row.name = data.name
        row.description = data.description
        row.purpose = "match" if data.target_worksheet_id else "duplicates"
        row.source_worksheet_id = data.source_worksheet_id
        row.target_worksheet_id = data.target_worksheet_id
        row.thresholds_json = _dumps(data.thresholds.to_dict())
        row.blocking_json = _dumps(data.blocking.to_dict())
        row.missing_value_policy = data.missing_policy.value
        row.version += 1
        row.updated_at = utc_now_iso()

    def list_profiles(self, workspace_id: str) -> list[MatchingProfile]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(MatchingProfileRow)
                .where(MatchingProfileRow.archived == 0)
                .order_by(MatchingProfileRow.name)
            ).scalars()
            return [self._profile(s, r) for r in rows]

    def get_profile(self, workspace_id: str, profile_id: str) -> MatchingProfile:
        with self._db(workspace_id).read() as s:
            return self._profile(s, self._active(s, profile_id))

    def create_profile(self, workspace_id: str, data: ProfileInput) -> MatchingProfile:
        try:
            with self._db(workspace_id).write() as s:
                row = MatchingProfileRow(id=new_id(), archived=0, version=0)
                self._apply(row, data)
                s.add(row)
                s.flush()
                self._write_rules(s, row.id, data.fields)
                s.flush()
                append_audit(
                    s,
                    AuditEvent(
                        event_type="matching.profile_created",
                        new_value=data.name,
                        detail={"profileId": row.id, "fields": len(data.fields)},
                    ),
                )
                return self._profile(s, row)
        except IntegrityError as exc:
            raise ProfileNameTakenError("profile name already exists", {"name": data.name}) from exc

    def update_profile(
        self, workspace_id: str, profile_id: str, data: ProfileInput, expected_version: int | None
    ) -> MatchingProfile:
        try:
            with self._db(workspace_id).write() as s:
                row = self._active(s, profile_id)
                if expected_version is not None and expected_version != row.version:
                    raise ConcurrencyConflictError(row.version)
                old = row.name
                s.query(MatchingRuleRow).filter(MatchingRuleRow.profile_id == profile_id).delete()
                s.flush()
                self._apply(row, data)
                self._write_rules(s, row.id, data.fields)
                s.flush()
                append_audit(
                    s,
                    AuditEvent(
                        event_type="matching.profile_updated",
                        old_value=old,
                        new_value=data.name,
                        detail={"profileId": row.id, "version": row.version, "fields": len(data.fields)},
                    ),
                )
                return self._profile(s, row)
        except IntegrityError as exc:
            raise ProfileNameTakenError("profile name already exists", {"name": data.name}) from exc

    def delete_profile(self, workspace_id: str, profile_id: str) -> bool:
        with self._db(workspace_id).write() as s:
            row = self._active(s, profile_id)
            runs = s.execute(
                select(func.count())
                .select_from(MatchingRunRow)
                .where(MatchingRunRow.profile_id == profile_id)
            ).scalar_one()
            if runs:  # keep runs explainable: archive and free the name
                row.archived = 1
                row.name = f"{row.name} ~{row.id[-6:]}"
            else:
                s.delete(row)
            append_audit(
                s,
                AuditEvent(
                    event_type="matching.profile_deleted", old_value=row.name, detail={"archived": bool(runs)}
                ),
            )
            return not runs

    # ============================================================ runs
    @staticmethod
    def _run(r: MatchingRunRow) -> MatchingRun:
        snapshot = json.loads(r.profile_snapshot_json)
        return MatchingRun(
            id=r.id,
            profile_id=r.profile_id,
            profile_name=str(snapshot.get("name", "")),
            status=RunStatus(r.status),
            job_id=r.job_id,
            source_worksheet_id=str(snapshot.get("sourceWorksheetId", "")),
            target_worksheet_id=snapshot.get("targetWorksheetId"),
            stats=json.loads(r.stats_json),
            started_at=r.started_at,
            finished_at=r.finished_at,
            field_map=tuple(
                (int(f["sourceCol"]), int(f["targetCol"] if f.get("targetCol") else f["sourceCol"]))
                for f in snapshot.get("fields", [])
                if f.get("sourceCol")
            ),
        )

    @staticmethod
    def _run_row(s: Session, run_id: str) -> MatchingRunRow:
        row = s.get(MatchingRunRow, run_id)
        if row is None:
            raise NotFoundError("run not found", {"runId": run_id})
        return row

    def create_run(
        self, workspace_id: str, profile: MatchingProfile, snapshot: dict[str, Any]
    ) -> MatchingRun:
        with self._db(workspace_id).write() as s:
            row = MatchingRunRow(
                id=new_id(),
                profile_id=profile.id,
                profile_snapshot_json=_dumps(snapshot),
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
                    event_type="matching.run_started",
                    new_value=profile.name,
                    detail={"runId": row.id, "profileId": profile.id, "version": profile.version},
                ),
            )
            return self._run(row)

    def set_run_job(self, workspace_id: str, run_id: str, job_id: str) -> None:
        with self._db(workspace_id).write() as s:
            self._run_row(s, run_id).job_id = job_id

    def start_run(self, workspace_id: str, run_id: str) -> None:
        with self._db(workspace_id).write() as s:
            self._run_row(s, run_id).status = RunStatus.RUNNING.value

    def finish_run(
        self, workspace_id: str, run_id: str, status: RunStatus, stats: dict[str, Any]
    ) -> MatchingRun:
        with self._db(workspace_id).write() as s:
            row = self._run_row(s, run_id)
            row.status = status.value
            row.stats_json = _dumps(stats)
            row.finished_at = utc_now_iso()
            if status is RunStatus.COMPLETED and row.profile_id is not None:
                older = s.execute(
                    select(MatchingRunRow).where(
                        MatchingRunRow.profile_id == row.profile_id,
                        MatchingRunRow.status == RunStatus.COMPLETED.value,
                        MatchingRunRow.id != run_id,
                    )
                ).scalars()
                for other in older:  # one current result per profile; old ones stay readable
                    other.status = RunStatus.SUPERSEDED.value
            append_audit(
                s,
                AuditEvent(
                    event_type="matching.run_finished",
                    new_value=status.value,
                    detail={"runId": run_id, **{k: v for k, v in stats.items() if isinstance(v, int | str)}},
                ),
            )
            return self._run(row)

    def get_run(self, workspace_id: str, run_id: str) -> MatchingRun:
        with self._db(workspace_id).read() as s:
            row = self._run_row(s, run_id)
            return replace(self._run(row), stale_reasons=_stale_reasons(s, row))

    def list_runs(self, workspace_id: str, limit: int) -> list[MatchingRun]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(MatchingRunRow)
                .order_by(MatchingRunRow.started_at.desc(), MatchingRunRow.id.desc())
                .limit(limit)
            ).scalars()
            return [replace(self._run(r), stale_reasons=_stale_reasons(s, r)) for r in rows]

    # ============================================================ results
    def add_groups(self, workspace_id: str, run_id: str, groups: Sequence[NewGroup]) -> None:
        """Groups in the given order (seq), candidates in group order (best first)."""
        with self._db(workspace_id).write() as s:
            g_seq = s.execute(
                select(func.coalesce(func.max(MatchGroupRow.seq), 0)).where(MatchGroupRow.run_id == run_id)
            ).scalar_one()
            c_seq = s.execute(
                select(func.coalesce(func.max(MatchCandidateRow.seq), 0)).where(
                    MatchCandidateRow.run_id == run_id
                )
            ).scalar_one()
            g_rows: list[dict[str, Any]] = []
            c_rows: list[dict[str, Any]] = []
            for g in groups:
                g_seq += 1
                gid = new_id()
                g_rows.append(
                    {
                        "id": gid,
                        "run_id": run_id,
                        "seq": g_seq,
                        "group_type": g.group_type.value,
                        "classification": g.classification.value,
                        "max_score": round(g.max_score, 2),
                        "min_pair_score": round(g.min_pair_score, 2),
                        "left_count": g.left_count,
                        "right_count": g.right_count,
                        "candidate_count": len(g.candidates),
                        "cohesion_flag": g.cohesion,
                        "status": GroupStatus.OPEN.value,
                        "status_reason": None,
                        "decided_at": None,
                        "decision_op_id": None,
                    }
                )
                for c in g.candidates:
                    c_seq += 1
                    c_rows.append(
                        {
                            "id": new_id(),
                            "run_id": run_id,
                            "group_id": gid,
                            "seq": c_seq,
                            "left_record_uid": c.left_uid,
                            "right_record_uid": c.right_uid,
                            "left_row": c.left_row,
                            "right_row": c.right_row,
                            "score": round(min(100.0, max(0.0, c.score)), 2),
                            "coverage": round(min(1.0, max(0.0, c.coverage)), 4),
                            "classification": c.classification.value,
                            "reasons_json": _dumps(c.reasons),
                            "flags_json": _dumps(list(c.flags)) if c.flags else None,
                            "status": CandidateStatus.CANDIDATE.value,
                            "status_reason": None,
                            "decided_at": None,
                        }
                    )
            for i in range(0, len(g_rows), _INSERT_BATCH):
                s.execute(insert(MatchGroupRow), g_rows[i : i + _INSERT_BATCH])
            for i in range(0, len(c_rows), _INSERT_BATCH):
                s.execute(insert(MatchCandidateRow), c_rows[i : i + _INSERT_BATCH])

    @staticmethod
    def _sheet_names(s: Session, ids: set[str]) -> dict[str, tuple[str, str]]:
        """worksheet id -> (sheet name, file id)."""
        if not ids:
            return {}
        rows = s.execute(
            select(WorksheetRow.id, WorksheetRow.original_name, WorksheetRow.source_file_id).where(
                WorksheetRow.id.in_(ids)
            )
        ).all()
        return {r[0]: (r[1], r[2]) for r in rows}

    @staticmethod
    def _run_sheets(s: Session, run_id: str) -> tuple[str, str]:
        row = s.get(MatchingRunRow, run_id)
        if row is None:
            raise NotFoundError("run not found", {"runId": run_id})
        snap = json.loads(row.profile_snapshot_json)
        left = str(snap.get("sourceWorksheetId", ""))
        return left, str(snap.get("targetWorksheetId") or left)

    @staticmethod
    def _candidate(
        r: MatchCandidateRow, sheets: tuple[str, str], names: dict[str, tuple[str, str]]
    ) -> Candidate:
        lw, rw = sheets
        ln, lf = names.get(lw, ("", ""))
        rn, rf = names.get(rw, ("", ""))
        return Candidate(
            id=r.id,
            group_id=r.group_id,
            left=Side(lf, lw, ln, r.left_row, f"A{r.left_row}", r.left_record_uid),
            right=Side(rf, rw, rn, r.right_row, f"A{r.right_row}", r.right_record_uid),
            score=r.score,
            coverage=r.coverage,
            classification=MatchClass(r.classification),
            reasons=json.loads(r.reasons_json),
            flags=tuple(json.loads(r.flags_json)) if r.flags_json else (),
            status=CandidateStatus(r.status),
        )

    @staticmethod
    def _group(r: MatchGroupRow, best: Candidate | None) -> MatchGroup:
        return MatchGroup(
            id=r.id,
            run_id=r.run_id,
            seq=r.seq,
            group_type=GroupType(r.group_type),
            classification=MatchClass(r.classification),
            max_score=r.max_score,
            min_pair_score=r.min_pair_score,
            left_count=r.left_count,
            right_count=r.right_count,
            candidate_count=r.candidate_count,
            status=GroupStatus(r.status),
            best=best,
            cohesion=r.cohesion_flag,
            primary_record_uid=r.primary_record_uid,
            status_reason=r.status_reason,
            decision_op_id=r.decision_op_id,
        )

    def list_groups(
        self, workspace_id: str, run_id: str, f: GroupFilter, page: PageRequest
    ) -> Page[MatchGroup]:
        after = _cursor(page)
        with self._db(workspace_id).read() as s:
            sheets = self._run_sheets(s, run_id)
            names = self._sheet_names(s, set(sheets))
            q = select(MatchGroupRow).where(MatchGroupRow.run_id == run_id, MatchGroupRow.seq > after)
            if f.classification is not None:
                q = q.where(MatchGroupRow.classification == f.classification.value)
            if f.status is not None:
                q = q.where(MatchGroupRow.status == f.status.value)
            if f.group_type is not None:
                q = q.where(MatchGroupRow.group_type == f.group_type.value)
            rows = list(s.execute(q.order_by(MatchGroupRow.seq).limit(page.limit + 1)).scalars())
            more = len(rows) > page.limit
            rows = rows[: page.limit]
            best: dict[str, Candidate] = {}
            if rows:
                first = (
                    select(MatchCandidateRow.group_id, func.min(MatchCandidateRow.seq).label("seq"))
                    .where(MatchCandidateRow.group_id.in_([r.id for r in rows]))
                    .group_by(MatchCandidateRow.group_id)
                    .subquery()
                )
                cands = s.execute(
                    select(MatchCandidateRow).join(
                        first,
                        (MatchCandidateRow.group_id == first.c.group_id)
                        & (MatchCandidateRow.seq == first.c.seq),
                    )
                ).scalars()
                best = {c.group_id: self._candidate(c, sheets, names) for c in cands}
            return Page(
                [self._group(r, best.get(r.id)) for r in rows],
                str(rows[-1].seq) if more and rows else None,
            )

    def group_counts(self, workspace_id: str, run_id: str) -> GroupCounts:
        with self._db(workspace_id).read() as s:
            self._run_row(s, run_id)

            def count_by(model: Any, col: Any) -> dict[str, int]:
                rows = s.execute(
                    select(col, func.count()).select_from(model).where(model.run_id == run_id).group_by(col)
                ).all()
                return {str(r[0]): int(r[1]) for r in rows}

            return GroupCounts(
                by_classification=count_by(MatchGroupRow, MatchGroupRow.classification),
                by_group_type=count_by(MatchGroupRow, MatchGroupRow.group_type),
                by_status=count_by(MatchGroupRow, MatchGroupRow.status),
                candidates_by_status=count_by(MatchCandidateRow, MatchCandidateRow.status),
            )

    def get_group(self, workspace_id: str, group_id: str) -> GroupDetail:
        with self._db(workspace_id).read() as s:
            row = s.get(MatchGroupRow, group_id)
            if row is None:
                raise NotFoundError("group not found", {"groupId": group_id})
            sheets = self._run_sheets(s, row.run_id)
            names = self._sheet_names(s, set(sheets))
            cands = [
                self._candidate(c, sheets, names)
                for c in s.execute(
                    select(MatchCandidateRow)
                    .where(MatchCandidateRow.group_id == group_id)
                    .order_by(MatchCandidateRow.seq)
                ).scalars()
            ]
            uids = sorted({c.left.record_uid for c in cands} | {c.right.record_uid for c in cands})
            records: list[RecordValues] = []
            for i in range(0, len(uids), _CHUNK):
                for rec in s.execute(
                    select(RecordRow).where(RecordRow.uid.in_(uids[i : i + _CHUNK]))
                ).scalars():
                    values = json.loads(rec.current_values)
                    records.append(
                        RecordValues(
                            rec.uid,
                            rec.worksheet_id,
                            rec.origin_row,
                            tuple(cell_from_dict(v) if v is not None else None for v in values),
                        )
                    )
            records.sort(key=lambda r: (r.worksheet_id != sheets[0], r.row))
            return GroupDetail(self._group(row, cands[0] if cands else None), tuple(cands), tuple(records))

    @staticmethod
    def _require_current(s: Session, run_id: str) -> None:
        run = s.get(MatchingRunRow, run_id)
        if run is None or run.status != RunStatus.COMPLETED.value:
            raise RunNotReadyError(
                "decisions need the current completed run", {"runId": run_id, "status": run and run.status}
            )

    def set_group_status(
        self, workspace_id: str, group_id: str, status: GroupStatus, reason: str | None
    ) -> MatchGroup:
        with self._db(workspace_id).write() as s:
            row = s.get(MatchGroupRow, group_id)
            if row is None:
                raise NotFoundError("group not found", {"groupId": group_id})
            self._require_current(s, row.run_id)
            old = row.status
            row.status = status.value
            row.status_reason = reason
            row.decided_at = utc_now_iso() if status is not GroupStatus.OPEN else None
            op_type = {GroupStatus.IGNORED: "mark_ignored", GroupStatus.KEPT_BOTH: "keep_both"}.get(status)
            row.decision_op_id = (
                record_decision(s, op_type, reason, {"groupId": group_id, "runId": row.run_id})
                if op_type
                else None
            )
            if status is GroupStatus.OPEN:
                row.primary_record_uid = None
            append_audit(
                s,
                AuditEvent(
                    event_type="matching.group_decided",
                    operation_id=row.decision_op_id,
                    old_value=old,
                    new_value=status.value,
                    detail={"groupId": group_id, "runId": row.run_id, "reason": reason},
                ),
            )
            return self._group(row, None)

    def set_group_primary(
        self, workspace_id: str, group_id: str, record_uid: str, reason: str | None
    ) -> None:
        with self._db(workspace_id).write() as s:
            row = s.get(MatchGroupRow, group_id)
            if row is None:
                raise NotFoundError("group not found", {"groupId": group_id})
            self._require_current(s, row.run_id)
            old = row.primary_record_uid
            row.primary_record_uid = record_uid
            row.decided_at = utc_now_iso()
            op_id = record_decision(
                s,
                "choose_primary",
                reason,
                {"groupId": group_id, "runId": row.run_id, "recordUid": record_uid},
            )
            row.decision_op_id = op_id
            append_audit(
                s,
                AuditEvent(
                    event_type="matching.primary_chosen",
                    operation_id=op_id,
                    old_value=old,
                    new_value=record_uid,
                    detail={"groupId": group_id, "runId": row.run_id, "reason": reason},
                ),
            )

    def set_candidate_status(
        self, workspace_id: str, candidate_id: str, status: CandidateStatus, reason: str | None
    ) -> Candidate:
        with self._db(workspace_id).write() as s:
            row = s.get(MatchCandidateRow, candidate_id)
            if row is None:
                raise NotFoundError("candidate not found", {"candidateId": candidate_id})
            self._require_current(s, row.run_id)
            old = row.status
            row.status = status.value
            row.status_reason = reason
            row.decided_at = utc_now_iso() if status is not CandidateStatus.CANDIDATE else None
            append_audit(
                s,
                AuditEvent(
                    event_type="matching.candidate_decided",
                    old_value=old,
                    new_value=status.value,
                    detail={
                        "candidateId": candidate_id,
                        "groupId": row.group_id,
                        "leftRow": row.left_row,
                        "rightRow": row.right_row,
                        "reason": reason,
                    },
                ),
            )
            sheets = self._run_sheets(s, row.run_id)
            return self._candidate(row, sheets, self._sheet_names(s, set(sheets)))

    # ============================================================ Phase 8.1
    def changed_records(self, workspace_id: str, run_id: str, uids: Sequence[str]) -> set[str]:
        if not uids:
            return set()
        with self._db(workspace_id).read() as s:
            row = self._run_row(s, run_id)
            changed = set(s.execute(_edits_after(s, row, uids)).scalars())
            seen: dict[str, int] = {}
            for left, right, lrow, rrow in s.execute(
                select(
                    MatchCandidateRow.left_record_uid,
                    MatchCandidateRow.right_record_uid,
                    MatchCandidateRow.left_row,
                    MatchCandidateRow.right_row,
                ).where(
                    MatchCandidateRow.run_id == run_id,
                    (MatchCandidateRow.left_record_uid.in_(list(uids)))
                    | (MatchCandidateRow.right_record_uid.in_(list(uids))),
                )
            ).all():
                seen.setdefault(left, lrow)
                seen.setdefault(right, rrow)
            for uid, origin_row in s.execute(
                select(RecordRow.uid, RecordRow.origin_row).where(RecordRow.uid.in_(list(uids)))
            ).all():
                if uid in seen and seen[uid] != origin_row:
                    changed.add(uid)  # moved by a row deletion, or deleted (negative position)
            return changed & set(uids)

    def list_templates(self, workspace_id: str) -> list[MatchingTemplate]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(MatchingTemplateRow).order_by(
                    MatchingTemplateRow.updated_at.desc(), MatchingTemplateRow.id
                )
            ).scalars()
            return [_template(r) for r in rows]

    def save_template(
        self,
        workspace_id: str,
        name: str,
        purpose: str,
        fields: Sequence[TemplateField],
        settings: dict[str, Any],
        source_profile_id: str | None,
    ) -> MatchingTemplate:
        now = utc_now_iso()
        payload = _dumps(
            [
                {"sourceHeader": f.source_header, "targetHeader": f.target_header, "settings": f.settings}
                for f in fields
            ]
        )
        with self._db(workspace_id).write() as s:
            row = s.execute(
                select(MatchingTemplateRow).where(MatchingTemplateRow.name == name)
            ).scalar_one_or_none()
            if row is None:
                row = MatchingTemplateRow(
                    id=new_id(),
                    name=name,
                    purpose=purpose,
                    fields_json=payload,
                    settings_json=_dumps(settings),
                    source_profile_id=source_profile_id,
                    use_count=0,
                    created_at=now,
                    updated_at=now,
                )
                s.add(row)
            else:
                row.purpose = purpose
                row.fields_json = payload
                row.settings_json = _dumps(settings)
                row.source_profile_id = source_profile_id
                row.updated_at = now
            s.flush()
            return _template(row)

    def delete_template(self, workspace_id: str, template_id: str) -> bool:
        with self._db(workspace_id).write() as s:
            row = s.get(MatchingTemplateRow, template_id)
            if row is None:
                return False
            s.delete(row)
            return True

    def touch_template(self, workspace_id: str, template_id: str) -> None:
        with self._db(workspace_id).write() as s:
            row = s.get(MatchingTemplateRow, template_id)
            if row is not None:
                row.use_count += 1
