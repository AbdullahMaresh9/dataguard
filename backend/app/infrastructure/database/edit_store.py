"""SQLite implementation of ``EditRepository``: grid views, search, undo/redo, restore-original
(API_CONTRACTS.md §6, §11; ADR-037; DATABASE.md §4.2 view snapshots).

Undo/redo model (one stack per workspace, ``operations.history_state``):
* undo takes the newest ``done`` user operation T, redo the oldest ``undone`` one; a new user
  operation drops every ``undone`` operation (the redo stack), like any editor.
* T not saved yet (``status=applied``): its cells are put back in the record store and T becomes
  ``reverted`` (redo re-applies it). Nothing reaches the file.
* T saved (``status=committed``): a ``compensation`` operation (``reverts_op_id=T``) is recorded with
  the previous values as pending changes, written by the next save like any edit. If the opposite
  compensation is still unsaved, it is simply reverted instead.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.domain.entities.audit import AuditEvent, RollbackStatus
from app.domain.entities.editing import (
    ColumnFilter,
    FilterOp,
    HistoryEntry,
    HistoryState,
    HistoryStepResult,
    LocateResult,
    SortKey,
    ViewInfo,
    ViewSpec,
)
from app.domain.entities.files import VersionInfo
from app.domain.entities.operations import Operation, RecordView
from app.domain.errors import (
    ConcurrencyConflictError,
    NotFoundError,
    NothingToUndoError,
    SaveInProgressError,
    UndoNotPossibleError,
    ValidationFailedError,
)
from app.domain.interfaces.editing import RestoreCommit
from app.domain.rules.cell_edit import restorable_value
from app.domain.rules.search import search_text
from app.domain.rules.view import fts_query, numeric_operand
from app.domain.value_objects.cell import CellValue, cell_from_dict, cell_ref, cell_to_dict
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database import quality_links, reconciliation_links
from app.infrastructure.database.audit_store import append_audit
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.file_store import (
    SqliteFileRepository,
    _audit_text,
    _bump,
    _check_revision,
    dumps,
    rowcount,
)
from app.infrastructure.database.models.files import (
    OperationItemRow,
    OperationRow,
    RecordRow,
    SaveJournalRow,
    SourceFileRow,
    ViewRowRow,
    ViewSnapshotRow,
    WorkbookManifestRow,
    WorkbookVersionRow,
    WorkingCopyRow,
    WorksheetRow,
)
from app.infrastructure.database.models.workspace import WorkspaceRow
from app.infrastructure.database.structure_store import reverse_all

VIEWS_KEPT_PER_SHEET = 4
HISTORY_LIMIT = 20


# ---------------------------------------------------------------------------------- SQL helpers
def _cell_sql(col: int) -> dict[str, str]:
    """SQL expressions over ``r.current_values`` for column ``col`` (1-based, validated int)."""
    k = int(col) - 1
    path = f"'$[{k}]"

    def field(name: str) -> str:
        return (
            f"(CASE json_extract(r.current_values, {path}.t') WHEN 'f' "
            f"THEN json_extract(r.current_values, {path}.c.{name}') "
            f"ELSE json_extract(r.current_values, {path}.{name}') END)"
        )

    et, raw, serial = field("t"), field("raw"), field("serial")
    return {
        "type": et,
        "raw": raw,
        "text": f"lower(COALESCE({raw}, ''))",
        "empty": f"(COALESCE({et}, 'z') = 'z')",
        "class": f"(CASE {et} WHEN 'n' THEN 0 WHEN 'd' THEN 0 WHEN 's' THEN 1 WHEN 'b' THEN 2 "
        f"WHEN 'e' THEN 3 ELSE 4 END)",
        "num": f"(CASE {et} WHEN 'n' THEN CAST({raw} AS REAL) WHEN 'd' THEN CAST({serial} AS REAL) END)",
    }


def _filter_sql(f: ColumnFilter, i: int, params: dict[str, Any], date1904: bool) -> str:
    e = _cell_sql(f.col)
    key = f"f{i}"
    params[key] = f.value.strip().lower()
    num = numeric_operand(f.value, date1904) if f.op not in (FilterOp.BLANK, FilterOp.NOT_BLANK) else None
    params[f"n{i}"] = num
    equals = f"({e['text']} = :{key} OR ({e['type']} = 'n' AND :n{i} IS NOT NULL AND {e['num']} = :n{i}))"
    match f.op:
        case FilterOp.CONTAINS:
            return f"instr({e['text']}, :{key}) > 0"
        case FilterOp.NOT_CONTAINS:
            return f"instr({e['text']}, :{key}) = 0"
        case FilterOp.EQUALS:
            return equals
        case FilterOp.NOT_EQUAL:
            return f"NOT {equals}"
        case FilterOp.STARTS_WITH:
            return f"substr({e['text']}, 1, length(:{key})) = :{key}"
        case FilterOp.ENDS_WITH:
            return (
                f"(length({e['text']}) >= length(:{key}) AND substr({e['text']}, -length(:{key})) = :{key})"
            )
        case FilterOp.BLANK:
            return e["empty"]
        case FilterOp.NOT_BLANK:
            return f"NOT {e['empty']}"
        case FilterOp.GT:
            return f"{e['num']} > :n{i}"
        case FilterOp.GTE:
            return f"{e['num']} >= :n{i}"
        case FilterOp.LT:
            return f"{e['num']} < :n{i}"
        case FilterOp.LTE:
            return f"{e['num']} <= :n{i}"
    raise ValidationFailedError("unknown filter", {"field": "filters"})  # pragma: no cover


def _order_sql(keys: Sequence[SortKey]) -> str:
    parts: list[str] = []
    for key in keys:
        e = _cell_sql(key.col)
        d = "DESC" if key.desc else "ASC"
        # Blanks always last (as in Excel), then numbers/dates < text < booleans < errors.
        parts += [f"{e['empty']} ASC", f"{e['class']} {d}", f"{e['num']} {d}", f"{e['text']} {d}"]
    parts.append("r.origin_row ASC")
    return ", ".join(parts)


def spec_to_json(spec: ViewSpec) -> dict[str, Any]:
    return {
        "sort": [{"col": k.col, "desc": k.desc} for k in spec.sort],
        "filters": [{"col": f.col, "op": f.op.value, "value": f.value} for f in spec.filters],
        "search": spec.search,
        "editedOnly": spec.edited_only,
    }


def spec_from_json(data: dict[str, Any]) -> ViewSpec:
    return ViewSpec(
        sort=tuple(SortKey(int(k["col"]), bool(k.get("desc"))) for k in data.get("sort", [])),
        filters=tuple(
            ColumnFilter(int(f["col"]), FilterOp(f["op"]), str(f.get("value", "")))
            for f in data.get("filters", [])
        ),
        search=data.get("search"),
        edited_only=bool(data.get("editedOnly")),
    )


# ---------------------------------------------------------------------------------- cell helpers
def _load(text_value: str) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(text_value)
    return out


def _as_cell(d: dict[str, Any] | None) -> CellValue | None:
    return cell_from_dict(d) if d is not None else None


def _same(a: CellValue | None, b: CellValue | None) -> bool:
    a_empty = a is None or a.is_empty
    b_empty = b is None or b.is_empty
    if a_empty or b_empty:
        return a_empty and b_empty
    assert a is not None and b is not None
    return a.same_content(b)


def _stored(d: dict[str, Any]) -> dict[str, Any] | None:
    """How a cell dict is kept in ``records.current_values``: a plain empty cell is ``null``."""
    return None if d.get("t") == "z" and "s" not in d else d


class _Cells:
    """Loaded ``records`` rows of one transaction, written back once at the end."""

    def __init__(self, s: Session, uids: Sequence[str]) -> None:
        self.rows = {
            r.uid: r for r in s.execute(select(RecordRow).where(RecordRow.uid.in_(list(uids)))).scalars()
        }
        self.values: dict[str, list[Any]] = {}

    def get(self, uid: str, col: int) -> dict[str, Any] | None:
        vals = self._vals(uid)
        return vals[col - 1] if col - 1 < len(vals) else None

    def set(self, uid: str, col: int, value: dict[str, Any] | None) -> None:
        vals = self._vals(uid)
        while len(vals) < col:
            vals.append(None)
        vals[col - 1] = value

    def _vals(self, uid: str) -> list[Any]:
        if uid not in self.values:
            row = self.rows.get(uid)
            if row is None:
                raise NotFoundError("record not found", {"recordUid": uid})
            self.values[uid] = json.loads(row.current_values)
        return self.values[uid]

    def flush(self) -> None:
        for uid, vals in self.values.items():
            while vals and vals[-1] is None:
                vals.pop()
            row = self.rows[uid]
            row.current_values = dumps(vals)
            row.search_text = search_text(cell_from_dict(c) if c else None for c in vals)


# ---------------------------------------------------------------------------------- repository
class SqliteEditRepository:
    def __init__(self, db_for: Callable[[str], SqliteDatabase]) -> None:
        self._db = db_for

    # ================================================================== views
    def create_view(self, workspace_id: str, worksheet_id: str, spec: ViewSpec, date1904: bool) -> ViewInfo:
        view_id = new_id()
        with self._db(workspace_id).write() as s:
            ws = s.get(WorksheetRow, worksheet_id)
            if ws is None:
                raise NotFoundError("worksheet not found", {"worksheetId": worksheet_id})
            if spec.natural:
                count = s.execute(
                    select(func.count())
                    .select_from(RecordRow)
                    .where(RecordRow.worksheet_id == worksheet_id, RecordRow.origin_row > 0)
                ).scalar_one()
            s.add(
                ViewSnapshotRow(
                    id=view_id,
                    worksheet_id=worksheet_id,
                    spec_json=dumps(spec_to_json(spec)),
                    row_count=0,
                    materialized=0 if spec.natural else 1,
                    created_at=utc_now_iso(),
                )
            )
            s.flush()
            if not spec.natural:
                params: dict[str, Any] = {"vid": view_id, "wid": worksheet_id}
                where = ["r.worksheet_id = :wid", "r.origin_row > 0"]  # deleted records sit at -rid
                if ws.header_row:
                    where.append("r.origin_row > :hdr")  # the header row stays out of sorted views
                    params["hdr"] = ws.header_row
                for i, f in enumerate(spec.filters):
                    where.append(_filter_sql(f, i, params, date1904))
                if spec.edited_only:
                    where.append("json(r.current_values) <> json(r.original_values)")
                if spec.search:
                    params["q"] = fts_query(spec.search)
                    where.append("r.rid IN (SELECT rowid FROM records_fts WHERE records_fts MATCH :q)")
                # Only validated ints (column indexes) and fixed fragments are formatted into the
                # statement; every user value is a bound parameter (see _filter_sql).
                sql = (
                    "INSERT INTO view_rows (view_id, position, rid) "  # noqa: S608
                    f"SELECT :vid, ROW_NUMBER() OVER (ORDER BY {_order_sql(spec.sort)}) - 1, r.rid "
                    f"FROM records r WHERE {' AND '.join(where)}"
                )
                count = rowcount(s.execute(text(sql), params))
            s.execute(update(ViewSnapshotRow).where(ViewSnapshotRow.id == view_id).values(row_count=count))
            old = (
                s.execute(
                    select(ViewSnapshotRow.id)
                    .where(ViewSnapshotRow.worksheet_id == worksheet_id)
                    .order_by(ViewSnapshotRow.created_at.desc(), ViewSnapshotRow.id.desc())
                    .offset(VIEWS_KEPT_PER_SHEET)
                )
                .scalars()
                .all()
            )
            if old:
                s.execute(delete(ViewRowRow).where(ViewRowRow.view_id.in_(old)))
                s.execute(delete(ViewSnapshotRow).where(ViewSnapshotRow.id.in_(old)))
        return ViewInfo(id=view_id, worksheet_id=worksheet_id, row_count=count, spec=spec)

    def get_view(self, workspace_id: str, view_id: str) -> ViewInfo:
        with self._db(workspace_id).read() as s:
            v = s.get(ViewSnapshotRow, view_id)
            if v is None:
                raise NotFoundError("view not found (expired)", {"viewId": view_id})
            return ViewInfo(
                id=v.id,
                worksheet_id=v.worksheet_id,
                row_count=v.row_count,
                spec=spec_from_json(json.loads(v.spec_json)),
            )

    def view_rows(self, workspace_id: str, view: ViewInfo, start: int, end: int) -> list[RecordView]:
        with self._db(workspace_id).read() as s:
            if view.spec.natural:
                rows = s.execute(
                    select(RecordRow)
                    .where(RecordRow.worksheet_id == view.worksheet_id, RecordRow.origin_row > 0)
                    .order_by(RecordRow.origin_row)
                    .limit(end - start)
                    .offset(start)
                ).scalars()
            else:
                rows = s.execute(
                    select(RecordRow)
                    .join(ViewRowRow, ViewRowRow.rid == RecordRow.rid)
                    .where(
                        ViewRowRow.view_id == view.id, ViewRowRow.position >= start, ViewRowRow.position < end
                    )
                    .order_by(ViewRowRow.position)
                ).scalars()
            return [SqliteFileRepository._record(r) for r in rows]

    def locate(
        self, workspace_id: str, worksheet_id: str, row: int, col: int, view: ViewInfo | None
    ) -> LocateResult:
        with self._db(workspace_id).read() as s:
            rec = s.execute(
                select(RecordRow.rid, RecordRow.uid).where(
                    RecordRow.worksheet_id == worksheet_id, RecordRow.origin_row == row
                )
            ).first()
            index: int | None = None
            if view is None or view.spec.natural:
                index = s.execute(
                    select(func.count())
                    .select_from(RecordRow)
                    .where(
                        RecordRow.worksheet_id == worksheet_id,
                        RecordRow.origin_row > 0,
                        RecordRow.origin_row < row,
                    )
                ).scalar_one()
                if rec is None and index >= (view.row_count if view else index + 1):
                    index = None
            elif rec is not None:
                index = s.execute(
                    select(ViewRowRow.position).where(ViewRowRow.view_id == view.id, ViewRowRow.rid == rec[0])
                ).scalar_one_or_none()
            return LocateResult(row=row, col=col, record_uid=rec[1] if rec else None, view_index=index)

    def search_records(
        self, workspace_id: str, worksheet_id: str, fts: str, after_row: int, limit: int
    ) -> list[RecordView]:
        with self._db(workspace_id).read() as s:
            rows = s.execute(
                select(RecordRow)
                .where(
                    RecordRow.worksheet_id == worksheet_id,
                    RecordRow.origin_row > max(after_row, 0),
                    RecordRow.rid.in_(
                        text("SELECT rowid FROM records_fts WHERE records_fts MATCH :q").bindparams(q=fts)
                    ),
                )
                .order_by(RecordRow.origin_row)
                .limit(limit)
            ).scalars()
            return [SqliteFileRepository._record(r) for r in rows]

    # ================================================================== history
    def history(self, workspace_id: str, limit: int = HISTORY_LIMIT) -> HistoryState:
        with self._db(workspace_id).read() as s:
            undo = (
                s.execute(
                    select(OperationRow)
                    .where(OperationRow.history_state == "done")
                    .order_by(OperationRow.seq.desc())
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            redo = (
                s.execute(
                    select(OperationRow)
                    .where(OperationRow.history_state == "undone")
                    .order_by(OperationRow.seq.asc())
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            revision = s.execute(select(WorkspaceRow.revision)).scalar_one()
            return HistoryState(
                undo=tuple(self._entry(s, o) for o in undo),
                redo=tuple(self._entry(s, o) for o in redo),
                revision=revision,
            )

    @staticmethod
    def _entry(s: Session, op: OperationRow) -> HistoryEntry:
        file_id, count = s.execute(
            select(func.min(OperationItemRow.source_file_id), func.count()).where(
                OperationItemRow.operation_id == op.id
            )
        ).one()
        name = None
        if file_id:
            src = s.get(SourceFileRow, file_id)
            name = src.display_name if src else None
        return HistoryEntry(
            operation_id=op.id,
            op_type=op.op_type,
            file_id=file_id,
            file_name=name,
            item_count=int(count),
            created_at=op.created_at,
            saved=op.status == "committed",
        )

    def undo(self, workspace_id: str, expected_revision: int) -> HistoryStepResult:
        return self._step(workspace_id, expected_revision, "undo")

    def redo(self, workspace_id: str, expected_revision: int) -> HistoryStepResult:
        return self._step(workspace_id, expected_revision, "redo")

    def _step(self, workspace_id: str, expected_revision: int, direction: str) -> HistoryStepResult:
        with self._db(workspace_id).write() as s:
            _check_revision(s, expected_revision)
            q = select(OperationRow)
            if direction == "undo":
                q = q.where(OperationRow.history_state == "done").order_by(OperationRow.seq.desc())
            else:
                q = q.where(OperationRow.history_state == "undone").order_by(OperationRow.seq.asc())
            target = s.execute(q.limit(1)).scalar_one_or_none()
            if target is None:
                raise NothingToUndoError(f"nothing to {direction}", {"direction": direction})
            items = list(
                s.execute(
                    select(OperationItemRow)
                    .where(OperationItemRow.operation_id == target.id)
                    .order_by(OperationItemRow.item_seq)
                ).scalars()
            )
            file_id = items[0].source_file_id if items else None
            if file_id:
                self._ensure_not_saving(s, file_id)
            compensation_id: str | None = None
            if target.status == "applied" and direction == "undo":
                self._revert(s, target, items, direction)
                mode = "reverted"
            elif target.status == "reverted" and direction == "redo":
                self._reapply(s, target, items)
                mode = "reverted"
            elif target.status == "committed":
                opposite = "redo" if direction == "undo" else "undo"
                pending = self._pending_compensation(s, target.id)
                if (
                    pending is not None
                    and json.loads(pending.source_context_json or "{}").get("direction") == opposite
                ):
                    comp_items = list(
                        s.execute(
                            select(OperationItemRow)
                            .where(OperationItemRow.operation_id == pending.id)
                            .order_by(OperationItemRow.item_seq)
                        ).scalars()
                    )
                    self._revert(s, pending, comp_items, direction)
                    mode = "reverted"
                else:
                    compensation_id = self._compensate(s, target, items, direction)
                    mode = "compensation"
            else:  # pragma: no cover - states are kept consistent by this class
                raise ConcurrencyConflictError(s.execute(select(WorkspaceRow.revision)).scalar_one())
            target.history_state = "undone" if direction == "undo" else "done"
            quality_links.on_history_step(s, target.id, direction)
            reconciliation_links.on_history_step(s, target.id, direction)
            revision = _bump(s)
            return HistoryStepResult(
                operation=Operation(
                    id=target.id,
                    seq=target.seq,
                    op_type=target.op_type,
                    status=target.status,
                    approval=target.approval,
                    reason=target.reason,
                    file_id=file_id,
                    item_count=len(items),
                    created_at=target.created_at,
                    revision=revision,
                    save_id=target.save_id,
                ),
                direction=direction,
                mode=mode,
                compensation_id=compensation_id,
                file_id=file_id,
                cells=len(items),
                revision=revision,
            )

    @staticmethod
    def _ensure_not_saving(s: Session, file_id: str) -> None:
        active = s.execute(
            select(func.count())
            .select_from(SaveJournalRow)
            .where(
                SaveJournalRow.source_file_id == file_id, SaveJournalRow.state.in_(("writing", "verified"))
            )
        ).scalar_one()
        if active:
            raise SaveInProgressError("a save of this file is running", {"fileId": file_id})

    @staticmethod
    def _pending_compensation(s: Session, op_id: str) -> OperationRow | None:
        return s.execute(
            select(OperationRow)
            .where(OperationRow.reverts_op_id == op_id, OperationRow.status == "applied")
            .order_by(OperationRow.seq.desc())
            .limit(1)
        ).scalar_one_or_none()

    def _revert(self, s: Session, op: OperationRow, items: list[OperationItemRow], direction: str) -> None:
        """Put the old values of an unsaved operation back in the record store."""
        cells = _Cells(s, [i.record_uid for i in items])
        for it in reversed(items):
            new, old = _load(it.new_value), _load(it.old_value)
            if not _same(_as_cell(cells.get(it.record_uid, it.col_index)), _as_cell(new)):
                raise ConcurrencyConflictError(s.execute(select(WorkspaceRow.revision)).scalar_one())
            cells.set(it.record_uid, it.col_index, _stored(old))
            it.status = "reverted"
            self._audit(s, op, it, f"operation.{direction}", new, old, RollbackStatus.REVERTED)
        cells.flush()
        op.status = "reverted"

    def _reapply(self, s: Session, op: OperationRow, items: list[OperationItemRow]) -> None:
        cells = _Cells(s, [i.record_uid for i in items])
        for it in items:
            new, old = _load(it.new_value), _load(it.old_value)
            if not _same(_as_cell(cells.get(it.record_uid, it.col_index)), _as_cell(old)):
                raise ConcurrencyConflictError(s.execute(select(WorkspaceRow.revision)).scalar_one())
            cells.set(it.record_uid, it.col_index, _stored(new))
            it.status = "applied"
            self._audit(s, op, it, "operation.redo", old, new, RollbackStatus.NONE)
        cells.flush()
        op.status = "applied"

    def _compensate(self, s: Session, op: OperationRow, items: list[OperationItemRow], direction: str) -> str:
        """Record the values to write back as a new pending ``compensation`` operation."""
        cells = _Cells(s, [i.record_uid for i in items])
        ws = s.execute(select(WorkspaceRow)).scalar_one()
        ws.ops_seq += 1
        comp_id = new_id()
        now = utc_now_iso()
        s.add(
            OperationRow(
                id=comp_id,
                seq=ws.ops_seq,
                op_type="compensation",
                status="applied",
                destructive=0,
                approval="not_required",
                reason=f"{direction} of operation {op.seq}",
                source_context_json=dumps({"direction": direction, "operationId": op.id}),
                reverts_op_id=op.id,
                created_at=now,
                applied_at=now,
                history_state=None,
            )
        )
        s.flush()
        for seq, it in enumerate(items, start=1):
            leaving, target = (
                (_load(it.new_value), _load(it.old_value))
                if direction == "undo"
                else (_load(it.old_value), _load(it.new_value))
            )
            current = cells.get(it.record_uid, it.col_index)
            if not _same(_as_cell(current), _as_cell(leaving)):
                raise ConcurrencyConflictError(ws.revision)
            value = restorable_value(_as_cell(target))
            if value is None:
                loc = json.loads(it.location_json)
                raise UndoNotPossibleError(
                    "previous value cannot be written back",
                    {"ref": loc.get("ref"), "reason": "formula_unknown"},
                )
            new_dict = cell_to_dict(value)
            style = (current or {}).get("s")
            if style is not None and "s" not in new_dict:
                new_dict["s"] = style
            cells.set(it.record_uid, it.col_index, _stored(new_dict))
            item = OperationItemRow(
                id=new_id(),
                operation_id=comp_id,
                item_seq=seq,
                kind="cell_set",
                source_file_id=it.source_file_id,
                worksheet_id=it.worksheet_id,
                record_uid=it.record_uid,
                col_index=it.col_index,
                location_json=it.location_json,
                old_value=dumps(current if current is not None else {"t": "z"}),
                new_value=dumps(new_dict),
                status="applied",
            )
            s.add(item)
            s.flush()
            self._audit(
                s,
                op,
                item,
                f"operation.{direction}",
                current or {"t": "z"},
                new_dict,
                RollbackStatus.REVERTED if direction == "undo" else RollbackStatus.NONE,
                compensation_id=comp_id,
            )
        cells.flush()
        return comp_id

    @staticmethod
    def _audit(
        s: Session,
        op: OperationRow,
        item: OperationItemRow,
        event: str,
        old: dict[str, Any],
        new: dict[str, Any],
        rollback: RollbackStatus,
        compensation_id: str | None = None,
    ) -> None:
        loc = json.loads(item.location_json)
        detail: dict[str, str | int | bool | None] = {"operationSeq": op.seq}
        if compensation_id:
            detail["compensationId"] = compensation_id
        append_audit(
            s,
            AuditEvent(
                event_type=event,
                operation_id=op.id,
                source_file_id=item.source_file_id,
                worksheet_name=loc.get("sheet"),
                location=loc.get("ref") or cell_ref(int(loc.get("row", 1)), item.col_index),
                old_value=_audit_text(_as_cell(old)),
                new_value=_audit_text(_as_cell(new)),
                approval_status="not_required",
                rollback_status=rollback,
                detail=detail,
            ),
        )

    # ================================================================== restore original
    def commit_restore(self, workspace_id: str, commit: RestoreCommit) -> VersionInfo:
        with self._db(workspace_id).write() as s:
            journal = s.get(SaveJournalRow, commit.save_id)
            if journal is None or journal.state != "verified" or journal.kind != "restore_original":
                raise ValidationFailedError("restore journal not verified", {"saveId": commit.save_id})
            wc = s.get(WorkingCopyRow, commit.file_id)
            if wc is None or wc.current_version_id != journal.base_version_id:
                raise ConcurrencyConflictError(s.execute(select(WorkspaceRow.revision)).scalar_one())
            now = utc_now_iso()
            s.add(
                WorkbookVersionRow(
                    id=commit.new_version_id,
                    source_file_id=commit.file_id,
                    version_no=commit.new_version_no,
                    parent_version_id=journal.base_version_id,
                    kind="restored_original",
                    relpath=commit.relpath,
                    sha256=commit.sha256,
                    size_bytes=commit.size,
                    verification_status="passed",
                    verification_report_json=dumps(commit.verification),
                    save_id=commit.save_id,
                    created_at=now,
                )
            )
            s.flush()
            s.add(
                WorkbookManifestRow(
                    id=new_id(),
                    version_id=commit.new_version_id,
                    relpath=commit.manifest_relpath,
                    sha256=commit.manifest_sha256,
                    generator_version=str(commit.inspection.manifest.get("generator", "")),
                    summary_json=dumps(commit.inspection.summary),
                )
            )
            wc.current_version_id = commit.new_version_id
            wc.updated_at = now
            structure_reverted = reverse_all(s, commit.file_id)  # the original has every row/column
            sheet_ids = list(
                s.execute(
                    select(WorksheetRow.id).where(WorksheetRow.source_file_id == commit.file_id)
                ).scalars()
            )
            reset = 0
            if sheet_ids:
                edited = s.execute(
                    select(RecordRow).where(
                        RecordRow.worksheet_id.in_(sheet_ids),
                        text("json(records.current_values) <> json(records.original_values)"),
                    )
                ).scalars()
                for rec in edited:
                    rec.current_values = rec.original_values
                    rec.search_text = search_text(
                        cell_from_dict(c) if c else None for c in json.loads(rec.original_values)
                    )
                    reset += 1
            op_ids = list(
                s.execute(
                    select(OperationItemRow.operation_id)
                    .where(OperationItemRow.source_file_id == commit.file_id)
                    .distinct()
                ).scalars()
            )
            discarded = rowcount(
                s.execute(
                    update(OperationItemRow)
                    .where(
                        OperationItemRow.source_file_id == commit.file_id,
                        OperationItemRow.status == "applied",
                    )
                    .values(status="reverted")
                )
            )
            if op_ids:
                s.execute(
                    update(OperationRow)
                    .where(OperationRow.id.in_(op_ids), OperationRow.status == "applied")
                    .values(status="reverted")
                )
                quality_links.on_restore(s, op_ids)
                reconciliation_links.on_restore(s, op_ids)
                # The history of this file ends here: undoing past a restore is not offered.
                s.execute(
                    update(OperationRow)
                    .where(OperationRow.id.in_(op_ids), OperationRow.history_state.in_(("done", "undone")))
                    .values(history_state="dropped")
                )
            for sheet in commit.inspection.sheets:
                s.execute(
                    update(WorksheetRow)
                    .where(
                        WorksheetRow.source_file_id == commit.file_id, WorksheetRow.sheet_index == sheet.index
                    )
                    .values(features_json=dumps(sheet.features), dimension_ref=sheet.dimension)
                )
            src = s.get(SourceFileRow, commit.file_id)
            assert src is not None
            previous = json.loads(src.risk_summary_json) if src.risk_summary_json else {}
            src.risk_summary_json = dumps(
                {
                    **commit.inspection.summary,
                    "options": previous.get("options", {}),
                    "flagDetails": previous.get("flagDetails", []),
                }
            )
            src.compatibility = commit.inspection.compatibility.value
            journal.state = "committed"
            journal.new_version_id = commit.new_version_id
            journal.updated_at = now
            append_audit(
                s,
                AuditEvent(
                    event_type="file.restored_original",
                    source_file_id=commit.file_id,
                    reason=commit.reason,
                    rollback_status=RollbackStatus.REVERTED,
                    detail={
                        "versionNo": commit.new_version_no,
                        "saveId": commit.save_id,
                        "recordsReset": reset,
                        "structureReverted": structure_reverted,
                        "pendingDiscarded": int(discarded or 0),
                        "sha256": commit.sha256,
                    },
                ),
            )
            _bump(s)
            return VersionInfo(
                id=commit.new_version_id,
                version_no=commit.new_version_no,
                sha256=commit.sha256,
                kind="restored_original",
            )

    def begin_restore(
        self, workspace_id: str, file_id: str, save_id: str, base_version_id: str, staged: str
    ) -> None:
        now = utc_now_iso()
        with self._db(workspace_id).write() as s:
            SqliteEditRepository._ensure_not_saving(s, file_id)
            s.add(
                SaveJournalRow(
                    id=save_id,
                    source_file_id=file_id,
                    kind="restore_original",
                    state="writing",
                    base_version_id=base_version_id,
                    staged_relpath=staged,
                    created_at=now,
                    updated_at=now,
                )
            )

    def edited_cell_count(self, workspace_id: str, file_id: str) -> int:
        """Cells whose current value differs from the original (what a restore would discard)."""
        with self._db(workspace_id).read() as s:
            sheet_ids = list(
                s.execute(select(WorksheetRow.id).where(WorksheetRow.source_file_id == file_id)).scalars()
            )
            if not sheet_ids:
                return 0
            count = 0
            for cur, orig in s.execute(
                select(RecordRow.current_values, RecordRow.original_values).where(
                    RecordRow.worksheet_id.in_(sheet_ids),
                    text("json(records.current_values) <> json(records.original_values)"),
                )
            ):
                a, b = json.loads(cur), json.loads(orig)
                for i in range(max(len(a), len(b))):
                    x = _as_cell(a[i]) if i < len(a) else None
                    y = _as_cell(b[i]) if i < len(b) else None
                    if not _same(x, y):
                        count += 1
            return count
