"""DATABASE.md §6: up → down → up for both schemas; PRAGMAs; restore on a failed upgrade."""

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.migrations import runner


def _tables(db: SqliteDatabase) -> set[str]:
    return {r[0] for r in db.pragma_rows("SELECT name FROM sqlite_master WHERE type IN ('table','trigger')")}


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("catalog", {"workspace_registry", "app_settings"}),
        (
            "workspace",
            {
                "workspace",
                "audit_logs",
                "jobs",
                "trg_audit_logs_no_update",
                "trg_audit_logs_no_delete",
                "trg_workspace_single_row",
                "trg_workspace_no_delete",
                "source_files",
                "import_history",
                "worksheets",
                "worksheet_columns",
                "records",
                "records_fts",
                "workbook_versions",
                "working_copies",
                "workbook_manifests",
                "operations",
                "operation_items",
                "save_journal",
                "view_snapshots",
                "view_rows",
                "canonical_fields",
                "column_mappings",
                "validation_profiles",
                "validation_rules",
                "validation_runs",
                "validation_issues",
                "cleaning_profiles",
                "cleaning_rules",
                "cleaning_runs",
                "cleaning_proposals",
            },
        ),
    ],
)
def test_upgrade_downgrade_upgrade(tmp_path: Path, kind: runner.SchemaKind, expected: set[str]) -> None:
    db = SqliteDatabase(tmp_path / f"{kind}.db")
    first = runner.upgrade_to_head(db, kind, tmp_path / "staging")
    assert first.from_revision is None and first.to_revision == runner.head_revision(kind)
    assert expected <= _tables(db)
    runner.downgrade(db, kind, "base")
    assert runner.current_revision(db) is None
    assert not (expected & _tables(db))
    runner.upgrade_to_head(db, kind, tmp_path / "staging")
    assert expected <= _tables(db)
    assert not runner.upgrade_to_head(db, kind, tmp_path / "staging").changed
    assert db.integrity_check() == [] and db.foreign_key_violations() == []
    db.dispose()


def test_pragmas_applied(tmp_path: Path) -> None:
    db = SqliteDatabase(tmp_path / "x.db")
    assert db.pragma_rows("PRAGMA journal_mode") == [("wal",)]
    assert db.pragma_rows("PRAGMA foreign_keys") == [(1,)]
    assert db.pragma_rows("PRAGMA synchronous") == [(2,)]  # FULL
    db.dispose()


def test_failed_upgrade_restores_previous_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = SqliteDatabase(tmp_path / "workspace.db")
    runner.upgrade_to_head(db, "workspace", tmp_path / "staging")
    with db.write() as s:
        s.execute(text("INSERT INTO workspace (id, name, created_at) VALUES ('w', 'n', 't')"))
    head = runner.head_revision("workspace")
    monkeypatch.setattr(runner, "head_revision", lambda _kind: "w9999")

    def broken_run(db_: SqliteDatabase, *_a: object, **_k: object) -> None:
        with db_.write() as s:
            s.execute(text("UPDATE workspace SET name = 'half-migrated'"))
        raise RuntimeError("simulated migration failure")

    monkeypatch.setattr(runner, "_run", broken_run)
    with pytest.raises(RuntimeError):
        runner.upgrade_to_head(db, "workspace", tmp_path / "staging")
    restored = SqliteDatabase(tmp_path / "workspace.db")
    assert restored.pragma_rows("SELECT name FROM workspace") == [("n",)]
    assert runner.current_revision(restored) == head
    assert list((tmp_path / "staging").iterdir()) == []  # no safety copy left behind
    restored.dispose()


def test_workspace_row_is_single_and_undeletable(tmp_path: Path) -> None:
    db = SqliteDatabase(tmp_path / "workspace.db")
    runner.upgrade_to_head(db, "workspace", tmp_path / "staging")
    with db.write() as s:
        s.execute(text("INSERT INTO workspace (id, name, created_at) VALUES ('w', 'n', 't')"))
    with pytest.raises(DBAPIError), db.write() as s:
        s.execute(text("INSERT INTO workspace (id, name, created_at) VALUES ('w2', 'n2', 't')"))
    with pytest.raises(DBAPIError), db.write() as s:
        s.execute(text("DELETE FROM workspace"))
    db.dispose()
