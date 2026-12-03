"""SQLite side of whole-row/column deletion (ADR-036 amended, w0008).

A deletion is one transaction next to the version swap: records below the deleted rows are
renumbered (deleted records keep their uid and move to the negative position ``-rid``), or the
deleted columns are cut out of every record's value lists together with the column metadata,
column mappings, matching rules and per-sheet validation rules that pointed at them. What is
needed to put everything back is kept in ``structure_edits.undo_json`` (undo, restore-original).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.orm import Session

from app.domain.entities.audit import AuditEvent
from app.domain.entities.files import VersionInfo
from app.domain.entities.structure import Axis, RemovedPreview, StructureEditInfo
from app.domain.errors import (
    ConcurrencyConflictError,
    NotFoundError,
    SaveInProgressError,
    UnsavedChangesError,
    ValidationFailedError,
)
from app.domain.interfaces.structure import StructureCommit, StructureUndoCommit
from app.domain.rules.search import search_text
from app.domain.rules.structure import restore_index, shift_index
from app.domain.value_objects.cell import cell_from_dict, column_letter
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database.audit_store import append_audit
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.file_store import _bump, dumps
from app.infrastructure.database.models.files import (
    OperationItemRow,
    OperationRow,
    RecordRow,
    SaveJournalRow,
    StructureEditRow,
    WorkbookManifestRow,
    WorkbookVersionRow,
    WorkingCopyRow,
    WorksheetColumnRow,
    WorksheetRow,
)
from app.infrastructure.database.models.matching import MatchingProfileRow, MatchingRuleRow
from app.infrastructure.database.models.quality import (
    CleaningProposalRow,
    ColumnMappingRow,
    ValidationIssueRow,
    ValidationRuleRow,
)
from app.infrastructure.database.models.workspace import WorkspaceRow

_PARK = 1_000_000_000  # temporary positions while renumbering (keeps UNIQUE(worksheet_id, origin_row))
_SHEET_FIELDS = ("max_row", "max_col", "header_row", "data_first_row", "data_last_row", "record_count")


def _display(cell: Any) -> str:
    if not cell:
        return ""
    v = cell_from_dict(cell)
    if v.formula is not None:
        return "=" + v.formula
    return v.raw


def _row_dicts(s: Session, model: Any, *where: Any) -> list[dict[str, Any]]:
    cols = [c.name for c in model.__table__.columns]
    return [{c: getattr(r, c) for c in cols} for r in s.execute(select(model).where(*where)).scalars()]


def _revision(s: Session) -> int:
    return int(s.execute(select(WorkspaceRow.revision)).scalar_one())


def _pending(s: Session, file_id: str) -> int:
    return int(
        s.execute(
            select(func.count())
            .select_from(OperationItemRow)
            .where(OperationItemRow.source_file_id == file_id, OperationItemRow.status == "applied")
        ).scalar_one()
    )


def _info(row: StructureEditRow, current_version_id: str | None) -> StructureEditInfo:
    return StructureEditInfo(
        id=row.id,
        file_id=row.source_file_id,
        worksheet_id=row.worksheet_id,
        axis=Axis(row.axis),
        indexes=tuple(json.loads(row.indexes_json)),
        status=row.status,
        created_at=row.created_at,
        undoable=row.status == "applied" and current_version_id == row.new_version_id,
        report=json.loads(row.report_json),
    )


def _add_version(
    s: Session,
    *,
    file_id: str,
    version_id: str,
    version_no: int,
    parent: str,
    relpath: str,
    sha256: str,
    size: int,
    verification: dict[str, Any],
    save_id: str,
    manifest_relpath: str,
    manifest_sha256: str,
    inspection: Any,
) -> None:
    now = utc_now_iso()
    s.add(
        WorkbookVersionRow(
            id=version_id,
            source_file_id=file_id,
            version_no=version_no,
            parent_version_id=parent,
            kind="committed",
            relpath=relpath,
            sha256=sha256,
            size_bytes=size,
            verification_status="passed",
            verification_report_json=dumps(verification),
            save_id=save_id,
            created_at=now,
        )
    )
    s.flush()
    s.add(
        WorkbookManifestRow(
            id=new_id(),
            version_id=version_id,
            relpath=manifest_relpath,
            sha256=manifest_sha256,
            generator_version=str(inspection.manifest.get("generator", "")),
            summary_json=dumps(inspection.summary),
        )
    )
    for sheet in inspection.sheets:
        s.execute(
            update(WorksheetRow)
            .where(WorksheetRow.source_file_id == file_id, WorksheetRow.sheet_index == sheet.index)
            .values(features_json=dumps(sheet.features), dimension_ref=sheet.dimension)
        )


def _journal(s: Session, save_id: str, file_id: str) -> tuple[SaveJournalRow, WorkingCopyRow]:
    journal = s.get(SaveJournalRow, save_id)
    if journal is None or journal.state != "verified":
        raise ValidationFailedError("save journal not verified", {"saveId": save_id})
    wc = s.get(WorkingCopyRow, file_id)
    if wc is None or wc.current_version_id != journal.base_version_id:
        raise ConcurrencyConflictError(_revision(s))
    if _pending(s, file_id):
        raise UnsavedChangesError("the file has unsaved changes", {"fileId": file_id})
    return journal, wc


# ------------------------------------------------------------------------------- record mutation
def _renumber(s: Session, moves: dict[int, int]) -> None:
    """``moves`` = rid → new positive position (or ``-rid`` for a soft delete), done in two steps."""
    if not moves:
        return
    rids = list(moves)
    for i in range(0, len(rids), 500):
        chunk = rids[i : i + 500]
        s.execute(
            update(RecordRow)
            .where(RecordRow.rid.in_(chunk))
            .values(origin_row=-_PARK - RecordRow.rid, current_row=-_PARK - RecordRow.rid)
        )
    s.execute(
        update(RecordRow),
        [{"rid": rid, "origin_row": pos, "current_row": pos} for rid, pos in moves.items()],
    )


def _delete_rows(s: Session, ws: WorksheetRow, deleted: Sequence[int]) -> dict[str, Any]:
    affected = s.execute(
        select(RecordRow.rid, RecordRow.uid, RecordRow.origin_row).where(
            RecordRow.worksheet_id == ws.id, RecordRow.origin_row >= deleted[0]
        )
    ).all()
    moves: dict[int, int] = {}
    removed: list[list[Any]] = []
    for rid, uid, row in affected:
        new = shift_index(row, deleted)
        if new is None:
            moves[rid] = -rid
            removed.append([uid, row])
        elif new != row:
            moves[rid] = new
    _renumber(s, moves)
    below = sum(1 for d in deleted if d <= ws.max_row)
    ws.max_row = max(0, ws.max_row - below)
    if ws.header_row is not None:
        ws.header_row = shift_index(ws.header_row, deleted)
    if ws.data_first_row is not None:
        first = ws.data_first_row
        ws.data_first_row = shift_index(first, deleted) or (first - sum(1 for d in deleted if d < first))
    if ws.data_last_row is not None:
        last = ws.data_last_row
        ws.data_last_row = max(0, last - sum(1 for d in deleted if d <= last))
    ws.record_count = max(0, ws.record_count - len(removed))
    return {"removed": removed}


def _undo_rows(s: Session, ws: WorksheetRow, deleted: Sequence[int], undo: dict[str, Any]) -> None:
    removed = dict(undo.get("removed", []))
    live = s.execute(
        select(RecordRow.rid, RecordRow.origin_row).where(
            RecordRow.worksheet_id == ws.id, RecordRow.origin_row >= deleted[0]
        )
    ).all()
    moves: dict[int, int] = {}
    for rid, row in live:
        new = restore_index(row, deleted)
        if new != row:
            moves[rid] = new
    if removed:
        for rid, uid in s.execute(
            select(RecordRow.rid, RecordRow.uid).where(RecordRow.uid.in_(list(removed)))
        ).all():
            moves[rid] = int(removed[uid])
    _renumber(s, moves)


def _cut(values: list[Any], deleted: Sequence[int]) -> tuple[list[Any], list[Any]]:
    out = list(values)
    taken: list[Any] = []
    for c in deleted:
        taken.append(values[c - 1] if c - 1 < len(values) else None)
    for c in reversed(deleted):
        if c - 1 < len(out):
            del out[c - 1]
    while out and out[-1] is None:
        out.pop()
    return out, taken


def _paste(values: list[Any], deleted: Sequence[int], taken: Sequence[Any], length: int) -> list[Any]:
    out = list(values)
    for c, v in zip(deleted, taken, strict=True):  # ascending: each insert lands at its old place
        out.extend([None] * (c - 1 - len(out)))
        out.insert(c - 1, v)
    del out[length:]
    out.extend([None] * (length - len(out)))
    return out


def _shift_cols_table(
    s: Session,
    model: Any,
    col_attr: str,
    where: Sequence[Any],
    deleted: Sequence[int],
    undo: dict[str, Any],
    key: str,
) -> None:
    rows = _row_dicts(s, model, *where)
    if not rows:
        return
    undo[key] = rows
    s.execute(delete(model).where(*where))
    keep: list[dict[str, Any]] = []
    for r in rows:
        col = r[col_attr]
        if col is None:
            keep.append(r)
            continue
        new = shift_index(int(col), deleted)
        if new is None:
            continue
        keep.append({**r, col_attr: new})
    if keep:
        s.execute(insert(model), keep)


def _delete_cols(s: Session, ws: WorksheetRow, deleted: Sequence[int]) -> dict[str, Any]:
    undo: dict[str, Any] = {"values": {}, "lengths": {}}
    for rec in s.execute(
        select(RecordRow).where(RecordRow.worksheet_id == ws.id, RecordRow.origin_row > 0)
    ).scalars():
        orig = json.loads(rec.original_values)
        cur = json.loads(rec.current_values)
        if len(orig) < deleted[0] and len(cur) < deleted[0]:
            continue
        new_orig, taken_o = _cut(orig, deleted)
        new_cur, taken_c = _cut(cur, deleted)
        undo["values"][rec.uid] = [taken_o, taken_c]
        undo["lengths"][rec.uid] = [len(orig), len(cur)]
        rec.original_values = dumps(new_orig)
        rec.current_values = dumps(new_cur)
        rec.search_text = search_text(cell_from_dict(c) if c else None for c in new_cur)
    columns = _row_dicts(s, WorksheetColumnRow, WorksheetColumnRow.worksheet_id == ws.id)
    undo["columns"] = columns
    s.execute(delete(WorksheetColumnRow).where(WorksheetColumnRow.worksheet_id == ws.id))
    kept = []
    for c in columns:
        new = shift_index(c["col_index"], deleted)
        if new is not None:
            kept.append({**c, "col_index": new, "col_letter": column_letter(new)})
    if kept:
        s.execute(insert(WorksheetColumnRow), kept)
    _shift_cols_table(
        s, ColumnMappingRow, "col_index", [ColumnMappingRow.worksheet_id == ws.id], deleted, undo, "mappings"
    )
    _shift_cols_table(
        s,
        ValidationRuleRow,
        "col_index",
        [ValidationRuleRow.worksheet_id == ws.id],
        deleted,
        undo,
        "validationRules",
    )
    profiles = {
        pid: (src, tgt)
        for pid, src, tgt in s.execute(
            select(
                MatchingProfileRow.id,
                MatchingProfileRow.source_worksheet_id,
                MatchingProfileRow.target_worksheet_id,
            ).where(
                or_(
                    MatchingProfileRow.source_worksheet_id == ws.id,
                    MatchingProfileRow.target_worksheet_id == ws.id,
                )
            )
        ).all()
    }
    if profiles:
        rules = _row_dicts(s, MatchingRuleRow, MatchingRuleRow.profile_id.in_(list(profiles)))
        undo["matchingRules"] = rules
        s.execute(delete(MatchingRuleRow).where(MatchingRuleRow.profile_id.in_(list(profiles))))
        kept_rules: list[dict[str, Any]] = []
        for r in rules:
            src, tgt = profiles[r["profile_id"]]
            new_r = dict(r)
            dropped = False
            if src == ws.id:
                n = shift_index(r["source_col"], deleted)
                dropped = dropped or n is None
                new_r["source_col"] = n
            if (tgt or src) == ws.id:
                n = shift_index(r["target_col"], deleted)
                dropped = dropped or n is None
                new_r["target_col"] = n
            if not dropped:
                kept_rules.append(new_r)
        if kept_rules:
            s.execute(insert(MatchingRuleRow), kept_rules)
    undo["maxCol"] = ws.max_col
    ws.max_col = max(0, ws.max_col - sum(1 for d in deleted if d <= ws.max_col))
    return undo


def _restore_table(s: Session, model: Any, where: Sequence[Any], rows: list[dict[str, Any]] | None) -> None:
    if rows is None:
        return
    s.execute(delete(model).where(*where))
    if rows:
        s.execute(insert(model), rows)


def _undo_cols(s: Session, ws: WorksheetRow, deleted: Sequence[int], undo: dict[str, Any]) -> None:
    values: dict[str, list[list[Any]]] = undo.get("values", {})
    lengths: dict[str, list[int]] = undo.get("lengths", {})
    if values:
        for rec in s.execute(select(RecordRow).where(RecordRow.uid.in_(list(values)))).scalars():
            taken_o, taken_c = values[rec.uid]
            len_o, len_c = lengths[rec.uid]
            orig = _paste(json.loads(rec.original_values), deleted, taken_o, len_o)
            cur = _paste(json.loads(rec.current_values), deleted, taken_c, len_c)
            rec.original_values = dumps(orig)
            rec.current_values = dumps(cur)
            rec.search_text = search_text(cell_from_dict(c) if c else None for c in cur)
    _restore_table(s, WorksheetColumnRow, [WorksheetColumnRow.worksheet_id == ws.id], undo.get("columns"))
    _restore_table(s, ColumnMappingRow, [ColumnMappingRow.worksheet_id == ws.id], undo.get("mappings"))
    _restore_table(
        s, ValidationRuleRow, [ValidationRuleRow.worksheet_id == ws.id], undo.get("validationRules")
    )
    rules = undo.get("matchingRules")
    if rules is not None:
        pids = sorted({r["profile_id"] for r in rules})
        existing = set(
            s.execute(select(MatchingProfileRow.id).where(MatchingProfileRow.id.in_(pids))).scalars()
        )
        _restore_table(
            s,
            MatchingRuleRow,
            [MatchingRuleRow.profile_id.in_(pids)],
            [r for r in rules if r["profile_id"] in existing],
        )
    if "maxCol" in undo:
        ws.max_col = int(undo["maxCol"])


def reverse_edit(s: Session, edit: StructureEditRow, status: str) -> None:
    """Put the records back as they were before ``edit`` (newer edits must be reversed first)."""
    ws = s.get(WorksheetRow, edit.worksheet_id)
    if ws is None:
        return
    deleted = tuple(json.loads(edit.indexes_json))
    undo = json.loads(edit.undo_json)
    if edit.axis == Axis.ROW.value:
        _undo_rows(s, ws, deleted, undo)
    else:
        _undo_cols(s, ws, deleted, undo)
    for name, value in undo.get("sheet", {}).items():
        if name in _SHEET_FIELDS:
            setattr(ws, name, value)
    edit.status = status
    edit.undone_at = utc_now_iso()


def reverse_all(s: Session, file_id: str) -> int:
    """Restore-original: every applied deletion of the file, newest first."""
    edits = list(
        s.execute(
            select(StructureEditRow)
            .where(StructureEditRow.source_file_id == file_id, StructureEditRow.status == "applied")
            .order_by(StructureEditRow.created_at.desc(), StructureEditRow.id.desc())
        ).scalars()
    )
    for e in edits:
        reverse_edit(s, e, "reverted")
    return len(edits)


def keep_versions(s: Session) -> set[str]:
    """Base versions still needed to undo a deletion (recovery must not purge them)."""
    current = set(s.execute(select(WorkingCopyRow.current_version_id)).scalars())
    return {
        base
        for base, new in s.execute(
            select(StructureEditRow.base_version_id, StructureEditRow.new_version_id).where(
                StructureEditRow.status == "applied"
            )
        ).all()
        if new in current
    }


def _stale_quality(s: Session, worksheet_id: str) -> None:
    s.execute(
        update(ValidationIssueRow)
        .where(ValidationIssueRow.worksheet_id == worksheet_id, ValidationIssueRow.status == "open")
        .values(status="superseded")
    )
    s.execute(
        update(CleaningProposalRow)
        .where(
            CleaningProposalRow.worksheet_id == worksheet_id,
            CleaningProposalRow.status.in_(("proposed", "approved")),
        )
        .values(status="stale")
    )


def _drop_history(s: Session, file_id: str) -> None:
    """Earlier edits address columns by index: undoing them after a deletion is not offered."""
    op_ids = list(
        s.execute(
            select(OperationItemRow.operation_id).where(OperationItemRow.source_file_id == file_id).distinct()
        ).scalars()
    )
    if op_ids:
        s.execute(
            update(OperationRow)
            .where(OperationRow.id.in_(op_ids), OperationRow.history_state.in_(("done", "undone")))
            .values(history_state="dropped")
        )


def _purgeable(s: Session, file_id: str, keep: set[str]) -> list[str]:
    """Version files of this file that are neither current nor needed for an undo."""
    now = utc_now_iso()
    out: list[str] = []
    for v in s.execute(
        select(WorkbookVersionRow).where(
            WorkbookVersionRow.source_file_id == file_id, WorkbookVersionRow.purged_at.is_(None)
        )
    ).scalars():
        if v.id not in keep:
            v.purged_at = now
            out.append(v.relpath)
    return out


class SqliteStructureRepository:
    def __init__(self, db_for: Callable[[str], SqliteDatabase]) -> None:
        self._db = db_for

    # --------------------------------------------------------------------------------- preview
    def removed_preview(
        self, workspace_id: str, worksheet_id: str, axis: Axis, indexes: tuple[int, ...], limit: int
    ) -> RemovedPreview:
        with self._db(workspace_id).read() as s:
            if axis is Axis.ROW:
                recs = s.execute(
                    select(RecordRow.origin_row, RecordRow.current_values)
                    .where(RecordRow.worksheet_id == worksheet_id, RecordRow.origin_row.in_(list(indexes)))
                    .order_by(RecordRow.origin_row)
                ).all()
                non_empty = 0
                samples: list[tuple[int, tuple[str, ...]]] = []
                for row, cur in recs:
                    cells = json.loads(cur)
                    non_empty += sum(1 for c in cells if c and c.get("t", "z") != "z")
                    if len(samples) < limit:
                        samples.append((row, tuple(_display(c) for c in cells[:8])))
                return RemovedPreview(non_empty, len(recs), (), tuple(samples))
            headers = {
                c.col_index: c.header_text or ""
                for c in s.execute(
                    select(WorksheetColumnRow).where(
                        WorksheetColumnRow.worksheet_id == worksheet_id,
                        WorksheetColumnRow.col_index.in_(list(indexes)),
                    )
                ).scalars()
            }
            ws = s.get(WorksheetRow, worksheet_id)
            header_row = ws.header_row if ws else None
            non_empty = 0
            touched = 0
            col_samples: dict[int, list[str]] = {c: [] for c in indexes}
            for row, cur in s.execute(
                select(RecordRow.origin_row, RecordRow.current_values)
                .where(RecordRow.worksheet_id == worksheet_id, RecordRow.origin_row > 0)
                .order_by(RecordRow.origin_row)
            ).all():
                cells = json.loads(cur)
                hit = False
                for c in indexes:
                    cell = cells[c - 1] if c - 1 < len(cells) else None
                    if cell and cell.get("t", "z") != "z":
                        non_empty += 1
                        hit = True
                        if row != header_row and len(col_samples[c]) < limit:
                            col_samples[c].append(_display(cell))
                touched += hit
            return RemovedPreview(
                non_empty,
                touched,
                tuple(headers.get(c, "") for c in indexes),
                tuple((c, tuple(col_samples[c])) for c in indexes),
            )

    # ---------------------------------------------------------------------------------- apply
    def begin_structure(
        self, workspace_id: str, file_id: str, save_id: str, base_version_id: str, staged: str
    ) -> None:
        now = utc_now_iso()
        with self._db(workspace_id).write() as s:
            active = s.execute(
                select(func.count())
                .select_from(SaveJournalRow)
                .where(
                    SaveJournalRow.source_file_id == file_id,
                    SaveJournalRow.state.in_(("writing", "verified")),
                )
            ).scalar_one()
            if active:
                raise SaveInProgressError("a save of this file is already running", {"fileId": file_id})
            if _pending(s, file_id):
                raise UnsavedChangesError("the file has unsaved changes", {"fileId": file_id})
            s.add(
                SaveJournalRow(
                    id=save_id,
                    source_file_id=file_id,
                    kind="save",
                    state="writing",
                    base_version_id=base_version_id,
                    staged_relpath=staged,
                    created_at=now,
                    updated_at=now,
                )
            )

    def commit_structure(self, workspace_id: str, commit: StructureCommit) -> tuple[VersionInfo, list[str]]:
        with self._db(workspace_id).write() as s:
            journal, wc = _journal(s, commit.save_id, commit.file_id)
            ws = s.get(WorksheetRow, commit.worksheet_id)
            if ws is None or ws.source_file_id != commit.file_id:
                raise NotFoundError("worksheet not found", {"worksheetId": commit.worksheet_id})
            base_version_id = journal.base_version_id
            sheet_before = {f: getattr(ws, f) for f in _SHEET_FIELDS}
            _add_version(
                s,
                file_id=commit.file_id,
                version_id=commit.new_version_id,
                version_no=commit.new_version_no,
                parent=base_version_id,
                relpath=commit.relpath,
                sha256=commit.sha256,
                size=commit.size,
                verification=commit.verification,
                save_id=commit.save_id,
                manifest_relpath=commit.manifest_relpath,
                manifest_sha256=commit.manifest_sha256,
                inspection=commit.inspection,
            )
            undo = (
                _delete_rows(s, ws, commit.indexes)
                if commit.axis is Axis.ROW
                else _delete_cols(s, ws, commit.indexes)
            )
            undo["sheet"] = sheet_before
            _stale_quality(s, ws.id)
            _drop_history(s, commit.file_id)
            now = utc_now_iso()
            wc.current_version_id = commit.new_version_id
            wc.updated_at = now
            journal.state = "committed"
            journal.new_version_id = commit.new_version_id
            journal.updated_at = now
            edit_id = new_id()
            s.add(
                StructureEditRow(
                    id=edit_id,
                    source_file_id=commit.file_id,
                    worksheet_id=ws.id,
                    axis=commit.axis.value,
                    indexes_json=dumps(list(commit.indexes)),
                    status="applied",
                    base_version_id=base_version_id,
                    base_relpath=commit.base_relpath,
                    new_version_id=commit.new_version_id,
                    save_id=commit.save_id,
                    undo_json=dumps(undo),
                    report_json=dumps(commit.report),
                    created_at=now,
                    undone_at=None,
                )
            )
            s.flush()
            purge = _purgeable(s, commit.file_id, {commit.new_version_id, base_version_id})
            append_audit(
                s,
                AuditEvent(
                    event_type="file.rows_deleted" if commit.axis is Axis.ROW else "file.columns_deleted",
                    source_file_id=commit.file_id,
                    detail={
                        "editId": edit_id,
                        "sheet": ws.original_name,
                        "indexes": ",".join(str(i) for i in commit.indexes[:50]),
                        "count": len(commit.indexes),
                        "versionNo": commit.new_version_no,
                        "saveId": commit.save_id,
                        "removedRecords": len(undo.get("removed", [])),
                    },
                ),
            )
            _bump(s)
            return (
                VersionInfo(
                    id=commit.new_version_id,
                    version_no=commit.new_version_no,
                    sha256=commit.sha256,
                    kind="committed",
                ),
                purge,
            )

    # ---------------------------------------------------------------------------------- undo
    def last_edit(self, workspace_id: str, file_id: str) -> StructureEditInfo | None:
        with self._db(workspace_id).read() as s:
            row = s.execute(
                select(StructureEditRow)
                .where(StructureEditRow.source_file_id == file_id)
                .order_by(StructureEditRow.created_at.desc(), StructureEditRow.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            if row is None:
                return None
            wc = s.get(WorkingCopyRow, file_id)
            return _info(row, wc.current_version_id if wc else None)

    def get_edit(self, workspace_id: str, edit_id: str) -> tuple[StructureEditInfo, str, str]:
        with self._db(workspace_id).read() as s:
            row = s.get(StructureEditRow, edit_id)
            if row is None:
                raise NotFoundError("structure edit not found", {"editId": edit_id})
            wc = s.get(WorkingCopyRow, row.source_file_id)
            base = s.get(WorkbookVersionRow, row.base_version_id)
            sha = base.sha256 if base is not None and base.purged_at is None else ""
            return _info(row, wc.current_version_id if wc else None), row.base_relpath, sha

    def commit_undo(self, workspace_id: str, commit: StructureUndoCommit) -> tuple[VersionInfo, list[str]]:
        with self._db(workspace_id).write() as s:
            journal, wc = _journal(s, commit.save_id, commit.file_id)
            edit = s.get(StructureEditRow, commit.edit_id)
            if edit is None or edit.status != "applied" or edit.new_version_id != journal.base_version_id:
                raise ConcurrencyConflictError(_revision(s))
            _add_version(
                s,
                file_id=commit.file_id,
                version_id=commit.new_version_id,
                version_no=commit.new_version_no,
                parent=journal.base_version_id,
                relpath=commit.relpath,
                sha256=commit.sha256,
                size=commit.size,
                verification={"checks": ["base_sha256"], "sha256": commit.sha256},
                save_id=commit.save_id,
                manifest_relpath=commit.manifest_relpath,
                manifest_sha256=commit.manifest_sha256,
                inspection=commit.inspection,
            )
            reverse_edit(s, edit, "undone")
            _stale_quality(s, edit.worksheet_id)
            _drop_history(s, commit.file_id)
            now = utc_now_iso()
            wc.current_version_id = commit.new_version_id
            wc.updated_at = now
            journal.state = "committed"
            journal.new_version_id = commit.new_version_id
            journal.updated_at = now
            s.flush()
            purge = _purgeable(s, commit.file_id, {commit.new_version_id})
            append_audit(
                s,
                AuditEvent(
                    event_type="file.structure_undone",
                    source_file_id=commit.file_id,
                    detail={"editId": edit.id, "axis": edit.axis, "versionNo": commit.new_version_no},
                ),
            )
            _bump(s)
            return (
                VersionInfo(
                    id=commit.new_version_id,
                    version_no=commit.new_version_no,
                    sha256=commit.sha256,
                    kind="committed",
                ),
                purge,
            )
