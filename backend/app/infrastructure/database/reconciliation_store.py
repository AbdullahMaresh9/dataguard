"""Reconciliation sessions and items (FR-08) on top of a completed two-file matching run.

The session is built once per run, streaming candidates and records in batches: every matched
pair becomes an item categorised by its per-field diff, and every record that matched nothing
becomes a source-only / target-only item. Items keep the build-time diff (``diff_json``, one letter
per field) for filtering; the API always shows the *current* values.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from app.domain.entities.audit import AuditEvent
from app.domain.entities.matching import RecordValues
from app.domain.entities.quality import RunStatus
from app.domain.entities.reconciliation import (
    ItemFilter,
    ItemStatus,
    ReconciliationSession,
    ReconItem,
)
from app.domain.errors import NotFoundError, RunNotReadyError, ValidationFailedError
from app.domain.interfaces.ports import Page, PageRequest
from app.domain.rules.reconcile import Category, CellState, FieldPair, categorize, diff
from app.domain.value_objects.cell import CellValue, cell_from_dict
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database.audit_store import append_audit
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.models.files import RecordRow
from app.infrastructure.database.models.matching import (
    MatchCandidateRow,
    MatchGroupRow,
    MatchingRunRow,
    ReconciliationItemRow,
    ReconciliationSessionRow,
)

_BATCH = 2000
_CHUNK = 900  # SQLite host-parameter limit headroom
_LETTER = {
    CellState.EQUAL: "E",
    CellState.DIFFERENT: "D",
    CellState.MISSING_LEFT: "L",
    CellState.MISSING_RIGHT: "R",
    CellState.BOTH_MISSING: "B",
}
_STATE = {v: k for k, v in _LETTER.items()}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _values(text: str) -> tuple[CellValue | None, ...]:
    return tuple(cell_from_dict(v) if v is not None else None for v in json.loads(text))


def states_of(code: str | None) -> tuple[CellState, ...]:
    return tuple(_STATE[c] for c in (code or ""))


class SqliteReconciliationRepository:
    def __init__(self, db: Callable[[str], SqliteDatabase]) -> None:
        self._db = db

    # ------------------------------------------------------------------ build
    def create_session(
        self,
        workspace_id: str,
        run_id: str,
        fields: Sequence[FieldPair],
        first_rows: tuple[int, int],
    ) -> ReconciliationSession:
        with self._db(workspace_id).write() as s:
            existing = s.execute(
                select(ReconciliationSessionRow).where(ReconciliationSessionRow.run_id == run_id)
            ).scalar_one_or_none()
            if existing is not None:
                return self._session(s, existing)
            run = s.get(MatchingRunRow, run_id)
            if run is None:
                raise NotFoundError("run not found", {"runId": run_id})
            if run.status != RunStatus.COMPLETED.value:
                raise RunNotReadyError(
                    "reconciliation needs the current completed run", {"runId": run_id, "status": run.status}
                )
            snapshot = json.loads(run.profile_snapshot_json)
            source_ws, target_ws = snapshot.get("sourceWorksheetId"), snapshot.get("targetWorksheetId")
            if not target_ws:
                raise ValidationFailedError(
                    "reconciliation compares two sheets: run the matching against a target sheet",
                    {"field": "runId", "reason": "single_sheet_run"},
                )
            now = utc_now_iso()
            session = ReconciliationSessionRow(
                id=new_id(),
                run_id=run_id,
                source_worksheet_id=source_ws,
                target_worksheet_id=target_ws,
                fields_json=_dumps([[f.left_col, f.right_col, f.header] for f in fields]),
                stats_json="{}",
                created_at=now,
            )
            s.add(session)
            s.flush()
            counts: dict[str, int] = {}
            seq = 0
            matched_left: set[str] = set()
            matched_right: set[str] = set()

            def flush(rows: list[dict[str, Any]]) -> None:
                if rows:
                    s.execute(insert(ReconciliationItemRow), rows)
                    rows.clear()

            pending: list[dict[str, Any]] = []
            q = (
                select(
                    MatchCandidateRow.id,
                    MatchCandidateRow.group_id,
                    MatchCandidateRow.left_record_uid,
                    MatchCandidateRow.right_record_uid,
                    MatchCandidateRow.left_row,
                    MatchCandidateRow.right_row,
                    MatchCandidateRow.score,
                    MatchCandidateRow.classification,
                    MatchGroupRow.group_type,
                )
                .join(MatchGroupRow, MatchGroupRow.id == MatchCandidateRow.group_id)
                .where(
                    MatchCandidateRow.run_id == run_id,
                    MatchCandidateRow.status != "rejected",
                    MatchCandidateRow.classification != "none",
                )
                .order_by(MatchGroupRow.seq, MatchCandidateRow.seq)
            )
            batch: list[Any] = []
            for cand in s.execute(q).yield_per(_BATCH):
                batch.append(cand)
                if len(batch) >= _BATCH:
                    seq = self._pair_items(s, session.id, batch, fields, seq, counts, pending)
                    matched_left.update(c.left_record_uid for c in batch)
                    matched_right.update(c.right_record_uid for c in batch)
                    flush(pending)
                    batch = []
            if batch:
                seq = self._pair_items(s, session.id, batch, fields, seq, counts, pending)
                matched_left.update(c.left_record_uid for c in batch)
                matched_right.update(c.right_record_uid for c in batch)
                flush(pending)
            for sheet, first, matched, cat, side in (
                (source_ws, first_rows[0], matched_left, Category.ONLY_SOURCE, "left"),
                (target_ws, first_rows[1], matched_right, Category.ONLY_TARGET, "right"),
            ):
                for uid, row in s.execute(
                    select(RecordRow.uid, RecordRow.origin_row)
                    .where(RecordRow.worksheet_id == sheet, RecordRow.origin_row >= max(first, 1))
                    .order_by(RecordRow.origin_row)
                ).yield_per(_BATCH):
                    if uid in matched:
                        continue
                    seq += 1
                    counts[cat.value] = counts.get(cat.value, 0) + 1
                    pending.append(
                        {
                            "id": new_id(),
                            "session_id": session.id,
                            "seq": seq,
                            "category": cat.value,
                            "left_record_uid": uid if side == "left" else None,
                            "right_record_uid": uid if side == "right" else None,
                            "left_row": row if side == "left" else None,
                            "right_row": row if side == "right" else None,
                            "candidate_id": None,
                            "group_id": None,
                            "score": None,
                            "diff_json": None,
                            "resolution_json": None,
                            "status": ItemStatus.OPEN.value,
                            "operation_id": None,
                            "decided_at": None,
                        }
                    )
                    if len(pending) >= _BATCH:
                        flush(pending)
            flush(pending)
            session.stats_json = _dumps({"categories": counts, "items": seq, "fields": len(fields)})
            append_audit(
                s,
                AuditEvent(
                    event_type="reconciliation.session_created",
                    detail={"sessionId": session.id, "runId": run_id, "items": seq, **counts},
                ),
            )
            s.flush()
            return self._session(s, session)

    @staticmethod
    def _pair_items(
        s: Session,
        session_id: str,
        batch: list[Any],
        fields: Sequence[FieldPair],
        seq: int,
        counts: dict[str, int],
        out: list[dict[str, Any]],
    ) -> int:
        uids = list({c.left_record_uid for c in batch} | {c.right_record_uid for c in batch})
        values: dict[str, tuple[CellValue | None, ...]] = {}
        for i in range(0, len(uids), _CHUNK):
            for uid, cur in s.execute(
                select(RecordRow.uid, RecordRow.current_values).where(RecordRow.uid.in_(uids[i : i + _CHUNK]))
            ):
                values[uid] = _values(cur)
        for c in batch:
            states = diff(fields, values.get(c.left_record_uid, ()), values.get(c.right_record_uid, ()))
            if c.group_type != "pair":
                cat = Category.DUPLICATE
            else:
                cat = categorize(states, c.classification == "conflicting")
            seq += 1
            counts[cat.value] = counts.get(cat.value, 0) + 1
            out.append(
                {
                    "id": new_id(),
                    "session_id": session_id,
                    "seq": seq,
                    "category": cat.value,
                    "left_record_uid": c.left_record_uid,
                    "right_record_uid": c.right_record_uid,
                    "left_row": c.left_row,
                    "right_row": c.right_row,
                    "candidate_id": c.id,
                    "group_id": c.group_id,
                    "score": c.score,
                    "diff_json": _dumps("".join(_LETTER[x] for x in states)),
                    "resolution_json": None,
                    # nothing to reconcile when every field is equal
                    "status": (ItemStatus.RESOLVED if cat is Category.IDENTICAL else ItemStatus.OPEN).value,
                    "operation_id": None,
                    "decided_at": None,
                }
            )
        return seq

    # ------------------------------------------------------------------ read
    def _session(self, s: Session, row: ReconciliationSessionRow) -> ReconciliationSession:
        status_counts = {
            str(st): int(n)
            for st, n in s.execute(
                select(ReconciliationItemRow.status, func.count())
                .where(ReconciliationItemRow.session_id == row.id)
                .group_by(ReconciliationItemRow.status)
            ).all()
        }
        return ReconciliationSession(
            id=row.id,
            run_id=row.run_id,
            source_worksheet_id=row.source_worksheet_id,
            target_worksheet_id=row.target_worksheet_id,
            fields=tuple(FieldPair(int(a), int(b), h) for a, b, h in json.loads(row.fields_json)),
            stats=json.loads(row.stats_json),
            status_counts=status_counts,
            created_at=row.created_at,
        )

    def get_session(self, workspace_id: str, session_id: str) -> ReconciliationSession:
        with self._db(workspace_id).read() as s:
            row = s.get(ReconciliationSessionRow, session_id)
            if row is None:
                raise NotFoundError("reconciliation session not found", {"sessionId": session_id})
            return self._session(s, row)

    def session_for_run(self, workspace_id: str, run_id: str) -> ReconciliationSession | None:
        with self._db(workspace_id).read() as s:
            row = s.execute(
                select(ReconciliationSessionRow).where(ReconciliationSessionRow.run_id == run_id)
            ).scalar_one_or_none()
            return self._session(s, row) if row is not None else None

    @staticmethod
    def _item(r: ReconciliationItemRow) -> ReconItem:
        return ReconItem(
            id=r.id,
            session_id=r.session_id,
            seq=r.seq,
            category=Category(r.category),
            left_uid=r.left_record_uid,
            right_uid=r.right_record_uid,
            left_row=r.left_row,
            right_row=r.right_row,
            candidate_id=r.candidate_id,
            group_id=r.group_id,
            score=r.score,
            status=ItemStatus(r.status),
            operation_id=r.operation_id,
        )

    def list_items(
        self, workspace_id: str, session_id: str, f: ItemFilter, page: PageRequest
    ) -> tuple[Page[ReconItem], dict[str, RecordValues]]:
        """A page of items plus the current values of the records they reference."""
        try:
            after = int(page.cursor) if page.cursor else 0
        except ValueError as exc:
            raise ValidationFailedError("invalid cursor", {"field": "cursor"}) from exc
        with self._db(workspace_id).read() as s:
            if s.get(ReconciliationSessionRow, session_id) is None:
                raise NotFoundError("reconciliation session not found", {"sessionId": session_id})
            q = select(ReconciliationItemRow).where(
                ReconciliationItemRow.session_id == session_id, ReconciliationItemRow.seq > after
            )
            if f.category is not None:
                q = q.where(ReconciliationItemRow.category == f.category.value)
            if f.status is not None:
                q = q.where(ReconciliationItemRow.status == f.status.value)
            rows = list(s.execute(q.order_by(ReconciliationItemRow.seq).limit(page.limit + 1)).scalars())
            more = len(rows) > page.limit
            rows = rows[: page.limit]
            items = [self._item(r) for r in rows]
            uids = list({u for it in items for u in (it.left_uid, it.right_uid) if u})
            return (
                Page(items, str(rows[-1].seq) if more and rows else None),
                self._records(s, uids),
            )

    @staticmethod
    def _records(s: Session, uids: Sequence[str]) -> dict[str, RecordValues]:
        out: dict[str, RecordValues] = {}
        for i in range(0, len(uids), _CHUNK):
            for rec in s.execute(select(RecordRow).where(RecordRow.uid.in_(uids[i : i + _CHUNK]))).scalars():
                out[rec.uid] = RecordValues(
                    rec.uid, rec.worksheet_id, rec.origin_row, _values(rec.current_values)
                )
        return out

    def get_items(self, workspace_id: str, item_ids: Sequence[str]) -> list[ReconItem]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(ReconciliationItemRow).where(ReconciliationItemRow.id.in_(list(item_ids)))
            ).scalars()
            return [self._item(r) for r in rows]

    def set_item_status(
        self, workspace_id: str, item_id: str, status: ItemStatus, reason: str | None
    ) -> ReconItem:
        """``skipped`` (leave unchanged on purpose) or back to ``open``; ``applied`` is set only by
        the operation that applies the item."""
        with self._db(workspace_id).write() as s:
            row = s.get(ReconciliationItemRow, item_id)
            if row is None:
                raise NotFoundError("reconciliation item not found", {"itemId": item_id})
            if row.status == ItemStatus.APPLIED.value:
                raise ValidationFailedError(
                    "this item was applied: undo the operation to change it",
                    {"field": "status", "reason": "applied"},
                )
            old = row.status
            s.execute(
                update(ReconciliationItemRow)
                .where(ReconciliationItemRow.id == item_id)
                .values(
                    status=status.value,
                    decided_at=utc_now_iso() if status is ItemStatus.SKIPPED else None,
                    resolution_json=_dumps({"reason": reason}) if reason else None,
                )
            )
            append_audit(
                s,
                AuditEvent(
                    event_type="reconciliation.item_decided",
                    old_value=old,
                    new_value=status.value,
                    detail={"itemId": item_id, "sessionId": row.session_id, "reason": reason},
                ),
            )
            s.flush()
            s.refresh(row)
            return self._item(row)
