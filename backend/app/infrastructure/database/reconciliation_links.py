"""Keeps match groups and reconciliation items in step with the operations that resolve them.

Runs inside the caller's write transaction (operation approval, undo/redo, restore-original), so a
group is ``resolved`` exactly while its ``merge_fields`` operation is applied, and a reconciliation
item is ``applied`` exactly while its ``reconcile_apply`` operation is (FR-07, FR-08, test F').

A later decision on the group (keep both, ignore, reopen) replaces ``decision_op_id``; redo of an
older merge then leaves the group alone, because it no longer points at that merge.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.domain.errors import ValidationFailedError
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database.models.files import OperationRow
from app.infrastructure.database.models.matching import MatchGroupRow, ReconciliationItemRow
from app.infrastructure.database.models.workspace import WorkspaceRow


def record_decision(s: Session, op_type: str, reason: str | None, context: dict[str, Any]) -> str:
    """A DB-only decision (keep_both / mark_ignored / choose_primary) as an operation row for the
    audit trail (FR-09.06). It changes no cell, has no items and is not on the undo stack."""
    ws = s.execute(select(WorkspaceRow)).scalar_one()
    ws.ops_seq += 1
    now = utc_now_iso()
    row = OperationRow(
        id=new_id(),
        seq=ws.ops_seq,
        op_type=op_type,
        status="applied",
        destructive=0,
        approval="not_required",
        reason=reason,
        source_context_json=json.dumps(context, ensure_ascii=False, separators=(",", ":")),
        created_at=now,
        applied_at=now,
    )
    s.add(row)
    s.flush()
    return row.id


def link_merge(s: Session, op_id: str, group_id: str, primary_uid: str | None, now: str) -> None:
    group = s.get(MatchGroupRow, group_id)
    if group is None or group.status == "resolved":
        raise ValidationFailedError(
            "this group was already merged", {"field": "matchGroupId", "reason": "merged"}
        )
    group.status = "resolved"
    group.decision_op_id = op_id
    group.decided_at = now
    if primary_uid is not None:
        group.primary_record_uid = primary_uid


def link_items(s: Session, op_id: str, item_ids: Sequence[str], now: str) -> None:
    ids = list(dict.fromkeys(item_ids))
    taken = s.execute(
        select(ReconciliationItemRow.id).where(
            ReconciliationItemRow.id.in_(ids), ReconciliationItemRow.status == "applied"
        )
    ).scalars()
    already = list(taken)
    if already:
        raise ValidationFailedError(
            "reconciliation item was already applied", {"field": "itemIds", "itemIds": already[:20]}
        )
    s.execute(
        update(ReconciliationItemRow)
        .where(ReconciliationItemRow.id.in_(ids))
        .values(status="applied", operation_id=op_id, decided_at=now)
    )


def on_history_step(s: Session, op_id: str, direction: str) -> None:
    undo = direction == "undo"
    s.execute(
        update(MatchGroupRow)
        .where(
            MatchGroupRow.decision_op_id == op_id,
            MatchGroupRow.status == ("resolved" if undo else "open"),
        )
        .values(status="open" if undo else "resolved")
    )
    s.execute(
        update(ReconciliationItemRow)
        .where(
            ReconciliationItemRow.operation_id == op_id,
            ReconciliationItemRow.status == ("applied" if undo else "open"),
        )
        .values(status="open" if undo else "applied")
    )


def on_restore(s: Session, op_ids: Sequence[str]) -> None:
    ids = list(op_ids)
    s.execute(
        update(MatchGroupRow)
        .where(MatchGroupRow.decision_op_id.in_(ids), MatchGroupRow.status == "resolved")
        .values(status="open", decision_op_id=None)
    )
    s.execute(
        update(ReconciliationItemRow)
        .where(ReconciliationItemRow.operation_id.in_(ids), ReconciliationItemRow.status == "applied")
        .values(status="open", operation_id=None)
    )
