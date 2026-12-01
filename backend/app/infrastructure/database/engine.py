"""SQLite access with the mandatory PRAGMAs and the Single-Writer rule (ADR-003, DATABASE.md §1).

* Every connection: ``foreign_keys=ON``, WAL, ``synchronous=FULL``, ``busy_timeout``.
* Reads use deferred transactions and may run concurrently (WAL).
* Writes are serialised by a per-database lock and start with ``BEGIN IMMEDIATE`` so the write
  lock is taken up-front (no ``database is locked`` surprises half-way through a transaction).
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import URL, Engine, create_engine, event, text
from sqlalchemy.orm import Session

PRAGMAS: tuple[str, ...] = (
    "PRAGMA foreign_keys=ON",
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=FULL",
    "PRAGMA busy_timeout=5000",
    "PRAGMA temp_store=MEMORY",
    "PRAGMA cache_size=-65536",
)
_IMMEDIATE = "dg_begin_immediate"


class SqliteDatabase:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._write_lock = threading.Lock()
        self.engine: Engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(path)),
            connect_args={"check_same_thread": False},
        )
        event.listen(self.engine, "connect", self._on_connect)
        event.listen(self.engine, "begin", self._on_begin)

    # SQLAlchemy recipe for full control of SQLite transactions: let pysqlite stay in autocommit
    # mode and emit BEGIN ourselves.
    @staticmethod
    def _on_connect(dbapi_conn: sqlite3.Connection, _record: Any) -> None:
        dbapi_conn.isolation_level = None
        cur = dbapi_conn.cursor()
        try:
            for pragma in PRAGMAS:
                cur.execute(pragma)
        finally:
            cur.close()

    @staticmethod
    def _on_begin(conn: Any) -> None:
        immediate = conn.get_execution_options().get(_IMMEDIATE, False)
        conn.exec_driver_sql("BEGIN IMMEDIATE" if immediate else "BEGIN")

    @contextmanager
    def read(self) -> Iterator[Session]:
        # Leaving the block closes the session: the connection's read transaction is rolled back
        # and loaded objects stay usable (detached, not expired).
        with Session(self.engine, expire_on_commit=False) as session:
            yield session

    @contextmanager
    def write(self) -> Iterator[Session]:
        """Serialised write transaction. Commits on success, rolls back on any exception."""
        with self._write_lock:
            bind = self.engine.execution_options(**{_IMMEDIATE: True})
            with Session(bind, expire_on_commit=False) as session:
                try:
                    yield session
                    session.commit()
                except BaseException:
                    session.rollback()
                    raise

    @property
    def write_lock(self) -> threading.Lock:
        return self._write_lock

    # ---- checks (DATABASE.md §7)
    def pragma_rows(self, pragma: str) -> list[tuple[Any, ...]]:
        with self.engine.connect() as conn:
            return [tuple(r) for r in conn.execute(text(pragma)).fetchall()]

    def quick_check(self) -> bool:
        return self.pragma_rows("PRAGMA quick_check") == [("ok",)]

    def integrity_check(self, max_errors: int = 100) -> list[str]:
        rows = self.pragma_rows(f"PRAGMA integrity_check({int(max_errors)})")
        return [] if rows == [("ok",)] else [str(r[0]) for r in rows]

    def foreign_key_violations(self) -> list[tuple[Any, ...]]:
        return self.pragma_rows("PRAGMA foreign_key_check")

    def backup_to(self, target: Path) -> None:
        """Consistent copy through the SQLite Online Backup API (includes WAL content)."""
        target.parent.mkdir(parents=True, exist_ok=True)
        src = sqlite3.connect(self.path)
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

    def dispose(self) -> None:
        self.engine.dispose()
