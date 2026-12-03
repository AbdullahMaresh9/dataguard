"""Cell edits as operations (API_CONTRACTS.md §10): ``cell_set`` and ``cleaning_apply`` (Phase 5).

Server-side preflight for every target cell: ``BLOCK`` risks refuse the operation
(PRESERVATION_RISK_BLOCKED); ``WARN`` risks must be acknowledged by code in the request
(otherwise CONFIRMATION_REQUIRED with the list of risks). The full preview/approve cycle with
confirmation tokens arrives with the editor (Phase 4) and reconciliation (Phase 7).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Sequence
from dataclasses import dataclass

from app.application.use_cases.reconciliation import sheet_field_pairs
from app.domain.entities.files import FileFormat, FileStatus, RiskFlag, RiskLevel, Worksheet
from app.domain.entities.inspection import SheetInfo
from app.domain.entities.matching import GroupStatus
from app.domain.entities.operations import NewOperation, NewOperationItem, Operation, OperationFilter
from app.domain.entities.quality import RunStatus
from app.domain.entities.reconciliation import ItemStatus
from app.domain.errors import (
    ConfirmationRequiredError,
    FileNotEditableError,
    NotFoundError,
    PreconditionRequiredError,
    PreservationRiskBlockedError,
    RecordsChangedError,
    RunNotReadyError,
    StaleProposalError,
    UnresolvedConflictError,
    ValidationFailedError,
)
from app.domain.interfaces.files import FileRepository
from app.domain.interfaces.matching import MatchingRepository
from app.domain.interfaces.ports import Page, PageRequest, WorkspaceRepository
from app.domain.interfaces.reconciliation import ReconciliationRepository
from app.domain.rules.cell_edit import MAX_COL, normalize_new_value
from app.domain.rules.cleaning import value_hash
from app.domain.rules.preservation import assess_cell_edit
from app.domain.rules.reconcile import (
    MAX_FIELDS,
    FieldPair,
    FieldSource,
    SourceKind,
    plan_transfer,
)
from app.domain.value_objects.cell import CellValue

MAX_ITEMS = 10_000
MAX_REASON = 1_000
PREVIEW_SAMPLE = 50
MAX_RECONCILE_ITEMS = 500


@dataclass(frozen=True, slots=True)
class CellSetItem:
    record_uid: str
    col: int
    new_value: CellValue
    base_hash: str | None = None  # the cell must still hold this value (cleaning/suggestions)


@dataclass(frozen=True, slots=True)
class CellSetRequest:
    items: tuple[CellSetItem, ...]
    reason: str | None = None
    acknowledged: tuple[str, ...] = ()
    op_type: str = "cell_set"
    proposal_ids: tuple[str, ...] = ()  # cleaning_apply: proposals this operation applies
    issue_ids: tuple[str, ...] = ()  # validation issues fixed by this edit


def sheet_info(ws: Worksheet) -> SheetInfo:
    return SheetInfo(
        index=ws.index,
        name=ws.name,
        state=ws.state,
        kind=str(ws.features.get("kind", "worksheet")),
        part=ws.features.get("part"),
        dimension=ws.dimension,
        is_rtl=ws.is_rtl,
        is_protected=ws.is_protected,
        editable=ws.editable,
        not_editable_reason=ws.features.get("notEditableReason"),
        features=ws.features,
        max_row=ws.max_row,
        max_col=ws.max_col,
    )


@dataclass(frozen=True, slots=True)
class MergeRequest:
    primary_record_uid: str
    secondary_record_uid: str
    field_sources: tuple[FieldSource, ...]
    match_group_id: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ReconcileEntry:
    item_id: str
    reference_side: str  # "left" (source sheet) | "right" (target sheet)
    field_sources: tuple[FieldSource, ...]  # columns of the corrected (non-reference) record


@dataclass(frozen=True, slots=True)
class ReconcileRequest:
    entries: tuple[ReconcileEntry, ...]
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class OperationPreview:
    operation: Operation
    items: tuple[NewOperationItem, ...]  # a sample (first PREVIEW_SAMPLE cells)
    cells_changed: int
    risks: tuple[RiskFlag, ...]
    confirmation_token: str | None


class OperationService:
    def __init__(
        self,
        workspaces: WorkspaceRepository,
        repo: FileRepository,
        matching: MatchingRepository | None = None,
        reconciliation: ReconciliationRepository | None = None,
    ) -> None:
        self._workspaces = workspaces
        self._repo = repo
        self._matching = matching
        self._recon = reconciliation
        self._key = secrets.token_bytes(32)  # previews do not survive a restart (re-preview)

    def get(self, workspace_id: str, operation_id: str) -> Operation:
        return self._repo.get_operation(workspace_id, operation_id)

    def cell_set(self, workspace_id: str, req: CellSetRequest, expected_revision: int | None) -> Operation:
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        if req.reason is not None and len(req.reason) > MAX_REASON:
            raise ValidationFailedError("reason too long", {"field": "reason"})
        items, risks = self._prepare(workspace_id, req.items)
        warned = [r for r in risks if r.level is RiskLevel.WARN]
        unacknowledged = [r for r in warned if r.code not in req.acknowledged]
        if unacknowledged:
            raise ConfirmationRequiredError(
                "risks must be acknowledged", {"risks": _risk_params(unacknowledged)}
            )
        op = NewOperation(
            op_type=req.op_type,
            reason=req.reason,
            items=tuple(items),
            acknowledged=_unique(warned),
            proposal_ids=req.proposal_ids,
            issue_ids=req.issue_ids,
        )
        return self._repo.record_operation(workspace_id, op, expected_revision)

    def _prepare(
        self, workspace_id: str, cells: Sequence[CellSetItem]
    ) -> tuple[list[NewOperationItem], list[RiskFlag]]:
        """Server-side preflight of target cells: one editable file, values normalised, stale
        bases refused, BLOCK risks refused. Returns the items and the remaining (WARN) risks."""
        if not cells or len(cells) > MAX_ITEMS:
            raise ValidationFailedError("operation needs 1..10000 items", {"field": "items"})
        seen: set[tuple[str, int]] = set()
        for it in cells:
            if not 1 <= it.col <= MAX_COL:
                raise ValidationFailedError("column out of range", {"field": "col"})
            if (it.record_uid, it.col) in seen:
                raise ValidationFailedError("the same cell appears twice", {"field": "items"})
            seen.add((it.record_uid, it.col))
        records = {r.uid: r for r in self._repo.records(workspace_id, [i.record_uid for i in cells])}
        missing = [i.record_uid for i in cells if i.record_uid not in records]
        if missing:
            raise NotFoundError("record not found", {"recordUid": missing[0]})
        sheets = {
            wid: self._repo.worksheet(workspace_id, wid) for wid in {r.worksheet_id for r in records.values()}
        }
        file_ids = {ws.file_id for ws in sheets.values()}
        if len(file_ids) != 1:
            raise ValidationFailedError("an operation edits exactly one file", {"field": "items"})
        file = self._repo.get_file(workspace_id, next(iter(file_ids)))
        if file.status not in (FileStatus.ANALYZED, FileStatus.HAS_ISSUES, FileStatus.PROCESSED):
            raise FileNotEditableError(
                "file is not ready for editing", {"fileId": file.id, "reason": file.status.value}
            )
        if file.format is FileFormat.XLS:
            raise FileNotEditableError(
                "XLS files are read-only", {"fileId": file.id, "reason": "xls_read_only"}
            )
        _version, _rel, summary = self._repo.manifest_info(workspace_id, file.id)
        date1904 = bool(summary.get("date1904"))
        date_styles = frozenset(int(x) for x in summary.get("dateStyles", []))
        infos = {wid: sheet_info(ws) for wid, ws in sheets.items()}
        items: list[NewOperationItem] = []
        risks: list[RiskFlag] = []
        stale: list[CellSetItem] = []
        for it in cells:
            rec = records[it.record_uid]
            info = infos[rec.worksheet_id]
            new = normalize_new_value(it.new_value, date1904)
            old = rec.current[it.col - 1] if it.col - 1 < len(rec.current) else None
            if it.base_hash is not None and value_hash(old) != it.base_hash:
                stale.append(it)
                continue
            for flag in assess_cell_edit(file.format, info, rec.row, it.col, old, new, date_styles):
                risks.append(
                    RiskFlag(
                        flag.code,
                        flag.level,
                        flag.reason_key,
                        flag.sheet,
                        {**flag.params, "row": rec.row, "col": it.col},
                    )
                )
            items.append(
                NewOperationItem(
                    file_id=file.id,
                    worksheet_id=rec.worksheet_id,
                    sheet_name=info.name,
                    record_uid=rec.uid,
                    row=rec.row,
                    col=it.col,
                    old=old,
                    new=new,
                )
            )
        if stale:
            raise StaleProposalError(
                "cell changed after the suggestion was made",
                {
                    "cells": [{"recordUid": i.record_uid, "col": i.col} for i in stale[:50]],
                    "count": len(stale),
                },
            )
        blocked = [r for r in risks if r.level is RiskLevel.BLOCK]
        if blocked:
            raise PreservationRiskBlockedError(
                "edit would damage the workbook", {"risks": _risk_params(blocked)}
            )
        return items, risks

    # ------------------------------------------------------------------ preview / approve
    def _preview(
        self, workspace_id: str, op: NewOperation, risks: Sequence[RiskFlag], expected_revision: int
    ) -> OperationPreview:
        digest = hashlib.sha256(
            repr([(i.record_uid, i.col, i.old, i.new) for i in op.items]).encode()
        ).hexdigest()
        token = hmac.new(
            self._key, f"{secrets.token_hex(8)}:{expected_revision}:{digest}".encode(), hashlib.sha256
        ).hexdigest()
        stored = self._repo.preview_operation(workspace_id, op, _token_hash(token), expected_revision)
        return OperationPreview(
            operation=stored,
            items=op.items[:PREVIEW_SAMPLE],
            cells_changed=len(op.items),
            risks=_unique([r for r in risks if r.level is RiskLevel.WARN]),
            confirmation_token=token,
        )

    def approve(self, workspace_id: str, operation_id: str, token: str) -> Operation:
        """Applies a previewed operation. The token proves the user saw this exact preview; the
        data must be unchanged since (same revision), otherwise CONFIRMATION_MISMATCH."""
        if not token or len(token) > 200:
            raise ValidationFailedError("confirmationToken is required", {"field": "confirmationToken"})
        return self._repo.approve_operation(workspace_id, operation_id, _token_hash(token))

    def reject(self, workspace_id: str, operation_id: str, reason: str | None) -> Operation:
        return self._repo.reject_operation(workspace_id, operation_id, _reason(reason))

    def preview_items(self, workspace_id: str, operation_id: str) -> list[NewOperationItem]:
        return self._repo.operation_preview_items(workspace_id, operation_id)

    def list(self, workspace_id: str, flt: OperationFilter, page: PageRequest) -> Page[Operation]:
        return self._repo.list_operations(workspace_id, flt, page)

    # ------------------------------------------------------------------ merge (FR-07.04)
    def merge_fields(
        self, workspace_id: str, req: MergeRequest, expected_revision: int | None
    ) -> OperationPreview:
        """Plans a field-by-field merge into the primary record; only its cells change, the
        secondary record and every other row stay as they are (SCOPE §4, BR-06, tests D' and E)."""
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        if req.primary_record_uid == req.secondary_record_uid:
            raise ValidationFailedError("choose two different records", {"field": "secondaryRecordUid"})
        _check_sources(req.field_sources)
        recs = {
            r.uid: r
            for r in self._repo.records(workspace_id, [req.primary_record_uid, req.secondary_record_uid])
        }
        for uid in (req.primary_record_uid, req.secondary_record_uid):
            if uid not in recs:
                raise NotFoundError("record not found", {"recordUid": uid})
        primary, secondary = recs[req.primary_record_uid], recs[req.secondary_record_uid]
        mapped: list[tuple[int, int]] = []
        if req.match_group_id is not None:
            if self._matching is None:  # pragma: no cover - wired in the container
                raise NotFoundError("matching is not available", {})
            detail = self._matching.get_group(workspace_id, req.match_group_id)
            run = self._matching.get_run(workspace_id, detail.group.run_id)
            if run.status is not RunStatus.COMPLETED:
                raise RunNotReadyError("decisions need the current completed run", {"runId": run.id})
            members = {r.uid for r in detail.records}
            if primary.uid not in members or secondary.uid not in members:
                raise ValidationFailedError(
                    "both records must belong to the group", {"field": "matchGroupId"}
                )
            if detail.group.status is GroupStatus.RESOLVED:
                raise ValidationFailedError(
                    "this group was already merged", {"field": "matchGroupId", "reason": "merged"}
                )
            changed = self._matching.changed_records(workspace_id, run.id, [primary.uid, secondary.uid])
            if changed:
                raise RecordsChangedError(
                    "records of this group changed after the run: run the matching again",
                    {"records": sorted(changed), "runId": run.id},
                )
            flip = primary.worksheet_id != run.source_worksheet_id
            mapped = [(tc, sc) if flip else (sc, tc) for sc, tc in run.field_map]
        pairs = self._pairs(workspace_id, primary.worksheet_id, secondary.worksheet_id, mapped)
        try:
            plan = plan_transfer(pairs, primary.current, secondary.current, req.field_sources, strict=True)
        except ValueError as exc:
            raise ValidationFailedError(str(exc), {"field": "fieldSources"}) from exc
        if plan.unresolved:
            headers = {p.left_col: p.header for p in pairs}
            raise UnresolvedConflictError(
                "choose a source for every field whose values differ",
                {"fields": [{"col": c, "header": headers.get(c)} for c in plan.unresolved[:100]]},
            )
        if not plan.cells:
            raise ValidationFailedError(
                "the merge changes no cell: keep the primary record instead",
                {"field": "fieldSources", "reason": "no_changes"},
            )
        items, risks = self._prepare(
            workspace_id, [CellSetItem(primary.uid, c.col, c.new) for c in plan.cells]
        )
        op = NewOperation(
            op_type="merge_fields",
            reason=_reason(req.reason),
            items=tuple(items),
            destructive=plan.destructive,
            group_id=req.match_group_id,
            primary_record_uid=primary.uid,
            context={
                "secondaryRecordUid": secondary.uid,
                "secondaryRow": secondary.row,
                "fieldSources": [
                    {"col": c.col, "source": c.source.value, "otherCol": c.other_col} for c in plan.cells
                ],
            },
        )
        return self._preview(workspace_id, op, risks, expected_revision)

    def _pairs(
        self, workspace_id: str, left_ws: str, right_ws: str, mapped: Sequence[tuple[int, int]]
    ) -> tuple[FieldPair, ...]:
        return sheet_field_pairs(self._repo, workspace_id, left_ws, right_ws, mapped)

    # ------------------------------------------------------------------ reconcile (FR-08.05)
    def reconcile_apply(
        self, workspace_id: str, req: ReconcileRequest, expected_revision: int | None
    ) -> OperationPreview:
        """Copies the chosen fields of the reference record into the other record of each item;
        fields without a choice stay unchanged (BR-08). All written records are in one file."""
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        if self._recon is None:  # pragma: no cover - wired in the container
            raise NotFoundError("reconciliation is not available", {})
        if not req.entries or len(req.entries) > MAX_RECONCILE_ITEMS:
            raise ValidationFailedError("1..500 items per operation", {"field": "entries"})
        ids = [e.item_id for e in req.entries]
        if len(set(ids)) != len(ids):
            raise ValidationFailedError("the same item appears twice", {"field": "entries"})
        found = {i.id: i for i in self._recon.get_items(workspace_id, ids)}
        cells: list[CellSetItem] = []
        context: list[dict[str, object]] = []
        destructive = False
        sessions: dict[str, tuple[FieldPair, ...]] = {}
        session_runs: dict[str, str] = {}
        for e in req.entries:
            item = found.get(e.item_id)
            if item is None:
                raise NotFoundError("reconciliation item not found", {"itemId": e.item_id})
            if item.status is ItemStatus.APPLIED:
                raise ValidationFailedError("item already applied", {"field": "entries", "itemId": item.id})
            if item.left_uid is None or item.right_uid is None:
                raise ValidationFailedError(
                    "the record exists in one sheet only: nothing to copy",
                    {"field": "entries", "itemId": item.id, "reason": "single_side"},
                )
            _check_sources(e.field_sources)
            if item.session_id not in sessions:
                session = self._recon.get_session(workspace_id, item.session_id)
                sessions[item.session_id] = session.fields
                session_runs[item.session_id] = session.run_id
            if self._matching is not None:
                changed = self._matching.changed_records(
                    workspace_id, session_runs[item.session_id], [item.left_uid, item.right_uid]
                )
                if changed:
                    raise RecordsChangedError(
                        "records of this item changed after the run: run the matching again",
                        {"records": sorted(changed), "itemId": item.id},
                    )
            pairs = sessions[item.session_id]
            ref_left = e.reference_side == "left"
            written_uid, other_uid = (
                (item.right_uid, item.left_uid) if ref_left else (item.left_uid, item.right_uid)
            )
            if ref_left:  # orient the pairs written -> reference
                pairs = tuple(FieldPair(p.right_col, p.left_col, p.header) for p in pairs)
            recs = {r.uid: r for r in self._repo.records(workspace_id, [written_uid, other_uid])}
            if written_uid not in recs or other_uid not in recs:
                raise NotFoundError("record not found", {"itemId": item.id})
            try:
                plan = plan_transfer(
                    pairs, recs[written_uid].current, recs[other_uid].current, e.field_sources, strict=False
                )
            except ValueError as exc:
                raise ValidationFailedError(str(exc), {"field": "fieldSources", "itemId": item.id}) from exc
            destructive = destructive or plan.destructive
            cells.extend(CellSetItem(written_uid, c.col, c.new) for c in plan.cells)
            context.append(
                {
                    "itemId": item.id,
                    "referenceSide": e.reference_side,
                    "referenceRecordUid": other_uid,
                    "fields": [
                        {"col": c.col, "source": c.source.value, "otherCol": c.other_col} for c in plan.cells
                    ],
                }
            )
        if not cells:
            raise ValidationFailedError(
                "no field was selected to copy", {"field": "fieldSources", "reason": "no_changes"}
            )
        items, risks = self._prepare(workspace_id, cells)
        op = NewOperation(
            op_type="reconcile_apply",
            reason=_reason(req.reason),
            items=tuple(items),
            destructive=destructive,
            reconciliation_item_ids=tuple(ids),
            context={"entries": context},
        )
        return self._preview(workspace_id, op, risks, expected_revision)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _reason(reason: str | None) -> str | None:
    clean = (reason or "").strip()
    if len(clean) > MAX_REASON:
        raise ValidationFailedError("reason too long", {"field": "reason"})
    return clean or None


def _check_sources(sources: Sequence[FieldSource]) -> None:
    if len(sources) > MAX_FIELDS:
        raise ValidationFailedError("too many fields", {"field": "fieldSources"})
    cols = [s.col for s in sources]
    if len(set(cols)) != len(cols):
        raise ValidationFailedError("the same field appears twice", {"field": "fieldSources"})
    for s in sources:
        if not 1 <= s.col <= MAX_COL or (s.other_col is not None and not 1 <= s.other_col <= MAX_COL):
            raise ValidationFailedError("column out of range", {"field": "fieldSources"})
        if s.source is SourceKind.CUSTOM and s.value is None:
            raise ValidationFailedError("a custom source needs a value", {"field": "fieldSources"})


def _unique(flags: Sequence[RiskFlag]) -> tuple[RiskFlag, ...]:
    seen: dict[str, RiskFlag] = {}
    for f in flags:
        seen.setdefault(f.code, f)
    return tuple(seen.values())


def _risk_params(flags: Sequence[RiskFlag]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for f in flags[:50]:
        out.append(
            {
                "code": f.code,
                "level": f.level.value,
                "reasonKey": f.reason_key,
                "sheet": f.sheet,
                "row": f.params.get("row"),
                "col": f.params.get("col"),
            }
        )
    return out
