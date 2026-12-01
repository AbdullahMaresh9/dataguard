"""Cell edits as operations (API_CONTRACTS.md §10): ``cell_set`` and ``cleaning_apply`` (Phase 5).

Server-side preflight for every target cell: ``BLOCK`` risks refuse the operation
(PRESERVATION_RISK_BLOCKED); ``WARN`` risks must be acknowledged by code in the request
(otherwise CONFIRMATION_REQUIRED with the list of risks). The full preview/approve cycle with
confirmation tokens arrives with the editor (Phase 4) and reconciliation (Phase 7).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.domain.entities.files import FileFormat, FileStatus, RiskFlag, RiskLevel, Worksheet
from app.domain.entities.inspection import SheetInfo
from app.domain.entities.operations import NewOperation, NewOperationItem, Operation
from app.domain.errors import (
    ConfirmationRequiredError,
    FileNotEditableError,
    NotFoundError,
    PreconditionRequiredError,
    PreservationRiskBlockedError,
    StaleProposalError,
    ValidationFailedError,
)
from app.domain.interfaces.files import FileRepository
from app.domain.interfaces.ports import WorkspaceRepository
from app.domain.rules.cell_edit import MAX_COL, normalize_new_value
from app.domain.rules.cleaning import value_hash
from app.domain.rules.preservation import assess_cell_edit
from app.domain.value_objects.cell import CellValue

MAX_ITEMS = 10_000
MAX_REASON = 1_000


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


class OperationService:
    def __init__(self, workspaces: WorkspaceRepository, repo: FileRepository) -> None:
        self._workspaces = workspaces
        self._repo = repo

    def get(self, workspace_id: str, operation_id: str) -> Operation:
        return self._repo.get_operation(workspace_id, operation_id)

    def cell_set(self, workspace_id: str, req: CellSetRequest, expected_revision: int | None) -> Operation:
        if expected_revision is None:
            raise PreconditionRequiredError("If-Match header is required")
        if not req.items or len(req.items) > MAX_ITEMS:
            raise ValidationFailedError("operation needs 1..10000 items", {"field": "items"})
        if req.reason is not None and len(req.reason) > MAX_REASON:
            raise ValidationFailedError("reason too long", {"field": "reason"})
        seen: set[tuple[str, int]] = set()
        for it in req.items:
            if not 1 <= it.col <= MAX_COL:
                raise ValidationFailedError("column out of range", {"field": "col"})
            if (it.record_uid, it.col) in seen:
                raise ValidationFailedError("the same cell appears twice", {"field": "items"})
            seen.add((it.record_uid, it.col))
        records = {r.uid: r for r in self._repo.records(workspace_id, [i.record_uid for i in req.items])}
        missing = [i.record_uid for i in req.items if i.record_uid not in records]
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
        for it in req.items:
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
