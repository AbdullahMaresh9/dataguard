"""Acceptance O: the audit log is append-only and tampering is detected."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.domain.entities.audit import AuditEvent
from app.domain.interfaces.ports import PageRequest
from app.infrastructure.database import audit_store
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.workspace_store import SqliteWorkspaceRepository


@pytest.fixture
def db(tmp_path: Path) -> Iterator[SqliteDatabase]:
    repo = SqliteWorkspaceRepository(tmp_path / "data")
    ws = repo.create("A")
    database = repo.workspace_db(ws.id)
    with database.write() as s:
        for i in range(4):
            audit_store.append_audit(s, AuditEvent(event_type="test.event", new_value=f"v{i}"))
    yield database
    repo.close()


def test_update_and_delete_blocked_by_triggers(db: SqliteDatabase) -> None:
    with pytest.raises(DBAPIError, match="append-only"), db.write() as s:
        s.execute(text("UPDATE audit_logs SET new_value = 'x' WHERE seq = 2"))
    with pytest.raises(DBAPIError, match="append-only"), db.write() as s:
        s.execute(text("DELETE FROM audit_logs WHERE seq = 2"))
    assert audit_store.verify(db).valid


def _bypass_triggers(db: SqliteDatabase, sql: str) -> None:
    with db.write() as s:
        s.execute(text("DROP TRIGGER trg_audit_logs_no_update"))
        s.execute(text("DROP TRIGGER trg_audit_logs_no_delete"))
        s.execute(text(sql))


def test_tampered_value_detected(db: SqliteDatabase) -> None:
    _bypass_triggers(db, "UPDATE audit_logs SET new_value = 'forged' WHERE seq = 3")
    result = audit_store.verify(db)
    assert not result.valid and result.first_broken_seq == 3


def test_truncation_detected_by_head_anchor(db: SqliteDatabase) -> None:
    _bypass_triggers(db, "DELETE FROM audit_logs WHERE seq = (SELECT MAX(seq) FROM audit_logs)")
    result = audit_store.verify(db)
    assert not result.valid and result.first_broken_seq == 5


def test_paging_newest_first(db: SqliteDatabase) -> None:
    first = audit_store.read_page(db, PageRequest(limit=2))
    assert [e.seq for e in first.items] == [5, 4] and first.next_cursor == "4"
    second = audit_store.read_page(db, PageRequest(limit=2, cursor=first.next_cursor))
    assert [e.seq for e in second.items] == [3, 2]
    last = audit_store.read_page(db, PageRequest(limit=2, cursor=second.next_cursor))
    assert [e.seq for e in last.items] == [1] and last.next_cursor is None
