"""Programmatic Alembic driver (ADR-026, DATABASE.md §6).

Before upgrading an *existing* database a consistent copy is written to ``staging/`` with the
SQLite Online Backup API. It is deleted as soon as the upgrade and the integrity checks pass, and
used to restore the file if anything fails. This is a technical safeguard for schema upgrades
only — not a backup feature (ADR-037).
"""

from __future__ import annotations

import contextlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.domain.errors import IntegrityViolationError
from app.infrastructure.database.engine import SqliteDatabase

SchemaKind = Literal["catalog", "workspace"]
_MIGRATIONS_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class MigrationResult:
    from_revision: str | None
    to_revision: str

    @property
    def changed(self) -> bool:
        return self.from_revision != self.to_revision


def alembic_config(kind: SchemaKind) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_MIGRATIONS_DIR / kind))
    return cfg


def head_revision(kind: SchemaKind) -> str:
    head = ScriptDirectory.from_config(alembic_config(kind)).get_current_head()
    if head is None:  # pragma: no cover - packaging error
        raise RuntimeError(f"no migrations found for {kind}")
    return head


def current_revision(db: SqliteDatabase) -> str | None:
    with db.engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def _run(db: SqliteDatabase, kind: SchemaKind, target: str, *, downgrade: bool = False) -> None:
    cfg = alembic_config(kind)
    with db.write_lock, db.engine.connect() as conn:
        cfg.attributes["connection"] = conn
        if downgrade:
            command.downgrade(cfg, target)
        else:
            command.upgrade(cfg, target)
        conn.commit()


def downgrade(db: SqliteDatabase, kind: SchemaKind, target: str) -> None:
    """Used by migration tests (DATABASE.md §6: head → downgrade → upgrade)."""
    _run(db, kind, target, downgrade=True)


def _remove_db_files(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            Path(f"{path}{suffix}").unlink()


def upgrade_to_head(db: SqliteDatabase, kind: SchemaKind, staging_dir: Path) -> MigrationResult:
    head = head_revision(kind)
    before = current_revision(db)
    if before == head:
        return MigrationResult(before, head)

    safety_copy: Path | None = None
    if before is not None:
        safety_copy = staging_dir / f"pre-migration-{kind}-{before}-{os.getpid()}.db"
        db.backup_to(safety_copy)
    try:
        _run(db, kind, "head")
        problems = db.integrity_check()
        if problems or db.foreign_key_violations():
            raise IntegrityViolationError(
                "integrity check failed after migration", {"kind": kind, "problems": problems[:5]}
            )
    except BaseException:
        if safety_copy is not None:
            db.dispose()
            _remove_db_files(db.path)
            safety_copy.replace(db.path)
            safety_copy = None
        raise
    finally:
        if safety_copy is not None:
            _remove_db_files(safety_copy)
    return MigrationResult(before, head)
