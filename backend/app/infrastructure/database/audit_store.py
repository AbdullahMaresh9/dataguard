"""Append-only, hash-chained audit log stored in workspace.db (ADR-022).

``append_audit`` must be called inside ``SqliteDatabase.write()`` so the entry is committed in the
same transaction as the change it describes, under the single-writer lock.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.domain.entities.audit import (
    AuditChainVerification,
    AuditEntry,
    AuditEvent,
    AuditFilter,
    AuditResult,
    RollbackStatus,
)
from app.domain.errors import ValidationFailedError
from app.domain.interfaces.ports import Page, PageRequest
from app.domain.rules.audit_chain import compute_entry_hash, verify_chain
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.models.workspace import AuditLogRow, WorkspaceRow


def append_audit(session: Session, event: AuditEvent, *, at: str | None = None) -> AuditEntry:
    ws = session.execute(select(WorkspaceRow)).scalar_one()
    seq = ws.audit_head_seq + 1
    entry_id = new_id()
    at = at or utc_now_iso()
    entry_hash = compute_entry_hash(ws.audit_head_hash, entry_id, seq, at, event)
    session.add(
        AuditLogRow(
            id=entry_id,
            seq=seq,
            at=at,
            event_type=event.event_type,
            actor=event.actor,
            operation_id=event.operation_id,
            source_file_id=event.source_file_id,
            worksheet_name=event.worksheet_name,
            location=event.location,
            old_value=event.old_value,
            new_value=event.new_value,
            reason=event.reason,
            approval_status=event.approval_status,
            detail_json=None if event.detail is None else json.dumps(event.detail, ensure_ascii=False),
            result=event.result.value,
            rollback_status=event.rollback_status.value,
            prev_hash=ws.audit_head_hash,
            entry_hash=entry_hash,
        )
    )
    prev = ws.audit_head_hash
    ws.audit_head_seq = seq
    ws.audit_head_hash = entry_hash
    session.flush()
    return AuditEntry(id=entry_id, seq=seq, at=at, event=event, prev_hash=prev, entry_hash=entry_hash)


def append_audit_many(session: Session, events: Sequence[AuditEvent], *, at: str | None = None) -> None:
    """``append_audit`` for many events at once: same chain, one bulk insert (large operations)."""
    if not events:
        return
    ws = session.execute(select(WorkspaceRow)).scalar_one()
    at = at or utc_now_iso()
    seq, head = ws.audit_head_seq, ws.audit_head_hash
    rows: list[dict[str, object]] = []
    for event in events:
        seq += 1
        entry_id = new_id()
        entry_hash = compute_entry_hash(head, entry_id, seq, at, event)
        rows.append(
            {
                "id": entry_id,
                "seq": seq,
                "at": at,
                "event_type": event.event_type,
                "actor": event.actor,
                "operation_id": event.operation_id,
                "source_file_id": event.source_file_id,
                "worksheet_name": event.worksheet_name,
                "location": event.location,
                "old_value": event.old_value,
                "new_value": event.new_value,
                "reason": event.reason,
                "approval_status": event.approval_status,
                "detail_json": None if event.detail is None else json.dumps(event.detail, ensure_ascii=False),
                "result": event.result.value,
                "rollback_status": event.rollback_status.value,
                "prev_hash": head,
                "entry_hash": entry_hash,
            }
        )
        head = entry_hash
    session.execute(insert(AuditLogRow), rows)
    ws.audit_head_seq = seq
    ws.audit_head_hash = head
    session.flush()


def _to_entry(row: AuditLogRow) -> AuditEntry:
    event = AuditEvent(
        event_type=row.event_type,
        actor=row.actor,
        result=AuditResult(row.result),
        reason=row.reason,
        detail=None if row.detail_json is None else json.loads(row.detail_json),
        operation_id=row.operation_id,
        source_file_id=row.source_file_id,
        worksheet_name=row.worksheet_name,
        location=row.location,
        old_value=row.old_value,
        new_value=row.new_value,
        approval_status=row.approval_status,
        rollback_status=RollbackStatus(row.rollback_status),
    )
    return AuditEntry(
        id=row.id, seq=row.seq, at=row.at, event=event, prev_hash=row.prev_hash, entry_hash=row.entry_hash
    )


def read_page(db: SqliteDatabase, page: PageRequest, filt: AuditFilter | None = None) -> Page[AuditEntry]:
    """Newest first; ``cursor`` is the ``seq`` of the last item of the previous page."""
    with db.read() as s:
        q = select(AuditLogRow).order_by(AuditLogRow.seq.desc()).limit(page.limit + 1)
        if filt is not None:
            if filt.at_from:
                q = q.where(AuditLogRow.at >= filt.at_from)
            if filt.at_before:
                q = q.where(AuditLogRow.at < filt.at_before)
            if filt.file_id:
                q = q.where(AuditLogRow.source_file_id == filt.file_id)
            if filt.operation_id:
                q = q.where(AuditLogRow.operation_id == filt.operation_id)
            if filt.event_type:
                if filt.event_type.endswith("*"):
                    q = q.where(AuditLogRow.event_type.startswith(filt.event_type[:-1], autoescape=True))
                else:
                    q = q.where(AuditLogRow.event_type == filt.event_type)
        if page.cursor is not None:
            if not page.cursor.isdigit():
                raise ValidationFailedError("invalid cursor", {"param": "cursor"})
            q = q.where(AuditLogRow.seq < int(page.cursor))
        rows = list(s.execute(q).scalars())
    more = len(rows) > page.limit
    rows = rows[: page.limit]
    return Page(items=[_to_entry(r) for r in rows], next_cursor=str(rows[-1].seq) if more else None)


def _iter_all(session: Session, batch: int = 2000) -> Iterator[AuditEntry]:
    last = 0
    while True:
        rows = list(
            session.execute(
                select(AuditLogRow).where(AuditLogRow.seq > last).order_by(AuditLogRow.seq).limit(batch)
            ).scalars()
        )
        if not rows:
            return
        for r in rows:
            yield _to_entry(r)
        last = rows[-1].seq


def verify(db: SqliteDatabase) -> AuditChainVerification:
    """Recompute the whole chain and compare its end with the anchor in the workspace row."""
    with db.read() as s:
        result = verify_chain(_iter_all(s))
        head = s.execute(select(WorkspaceRow.audit_head_seq, WorkspaceRow.audit_head_hash)).one()
        if not result.valid:
            return result
        last_hash = s.execute(
            select(AuditLogRow.entry_hash).order_by(AuditLogRow.seq.desc()).limit(1)
        ).scalar_one_or_none()
    if result.checked != head.audit_head_seq or (last_hash is not None and last_hash != head.audit_head_hash):
        # Entries after the last verifiable one are missing (truncation) or the anchor was altered.
        return AuditChainVerification(
            valid=False, checked=result.checked, first_broken_seq=result.checked + 1
        )
    return result


class SqliteAuditReader:
    """``AuditReader`` port over the per-workspace databases."""

    def __init__(self, resolve_db: Callable[[str], SqliteDatabase]) -> None:
        self._resolve_db = resolve_db

    def page(self, workspace_id: str, page: PageRequest, filt: AuditFilter | None = None) -> Page[AuditEntry]:
        return read_page(self._resolve_db(workspace_id), page, filt)

    def event_types(self, workspace_id: str) -> list[str]:
        with self._resolve_db(workspace_id).read() as s:
            return sorted(s.execute(select(AuditLogRow.event_type).distinct()).scalars())

    def verify(self, workspace_id: str) -> AuditChainVerification:
        return verify(self._resolve_db(workspace_id))
