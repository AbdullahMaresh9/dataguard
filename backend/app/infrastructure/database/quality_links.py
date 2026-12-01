"""Keeps cleaning proposals and validation issues in step with the operations that apply them.

Runs inside the caller's write transaction (``record_operation``, undo/redo, restore-original), so a
proposal is ``applied`` exactly when its operation is, and ``reverted`` when it is undone (FR-04.07).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.orm import Session

from app.domain.errors import StaleProposalError
from app.infrastructure.database.models.quality import CleaningProposalRow, ValidationIssueRow


def link_proposals(s: Session, op_id: str, proposal_ids: Sequence[str], now: str) -> None:
    ids = list(dict.fromkeys(proposal_ids))
    result = cast(
        "CursorResult[object]",
        s.execute(
            update(CleaningProposalRow)
            .where(CleaningProposalRow.id.in_(ids), CleaningProposalRow.status == "approved")
            .values(status="applied", operation_id=op_id, decided_at=now)
        ),
    )
    if result.rowcount != len(ids):  # a decision changed between the check and this write
        changed = list(
            s.execute(
                select(CleaningProposalRow.id).where(
                    CleaningProposalRow.id.in_(ids), CleaningProposalRow.operation_id != op_id
                )
            ).scalars()
        )
        raise StaleProposalError("proposal is no longer approved", {"proposalIds": changed[:20]})


def resolve_issues(s: Session, op_id: str, issue_ids: Sequence[str]) -> None:
    s.execute(
        update(ValidationIssueRow)
        .where(ValidationIssueRow.id.in_(list(issue_ids)), ValidationIssueRow.status == "open")
        .values(status="resolved", resolved_by_op_id=op_id)
    )


def on_history_step(s: Session, op_id: str, direction: str) -> None:
    """Undo puts applied proposals back to ``reverted`` and reopens fixed issues; redo re-applies."""
    undo = direction == "undo"
    s.execute(
        update(CleaningProposalRow)
        .where(
            CleaningProposalRow.operation_id == op_id,
            CleaningProposalRow.status == ("applied" if undo else "reverted"),
        )
        .values(status="reverted" if undo else "applied")
    )
    s.execute(
        update(ValidationIssueRow)
        .where(
            ValidationIssueRow.resolved_by_op_id == op_id,
            ValidationIssueRow.status == ("resolved" if undo else "open"),
        )
        .values(status="open" if undo else "resolved")
    )


def on_restore(s: Session, op_ids: Sequence[str]) -> None:
    """Restore-original drops the file's edits: their proposals are reverted, issues reopened."""
    ids = list(op_ids)
    s.execute(
        update(CleaningProposalRow)
        .where(CleaningProposalRow.operation_id.in_(ids), CleaningProposalRow.status == "applied")
        .values(status="reverted")
    )
    s.execute(
        update(ValidationIssueRow)
        .where(ValidationIssueRow.resolved_by_op_id.in_(ids), ValidationIssueRow.status == "resolved")
        .values(status="open", resolved_by_op_id=None)
    )
