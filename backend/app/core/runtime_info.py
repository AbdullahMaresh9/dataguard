"""Facts about the running interpreter and its SQLite build (no network, no side effects)."""

from __future__ import annotations

import platform
import sqlite3
import sys
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SqliteCapabilities:
    version: str
    fts5: bool
    json: bool


def probe_sqlite() -> SqliteCapabilities:
    """Probe the bundled SQLite library using a throw-away in-memory database."""
    conn = sqlite3.connect(":memory:")
    try:
        try:
            conn.execute("CREATE VIRTUAL TABLE probe USING fts5(x)")
            fts5 = True
        except sqlite3.OperationalError:
            fts5 = False
        try:
            conn.execute("SELECT json_extract('[1,2]', '$[1]')").fetchone()
            json_ok = True
        except sqlite3.OperationalError:
            json_ok = False
        return SqliteCapabilities(version=sqlite3.sqlite_version, fts5=fts5, json=json_ok)
    finally:
        conn.close()


def python_version() -> str:
    return sys.version.split()[0]


def platform_name() -> str:
    return f"{platform.system()} {platform.release()} ({platform.machine()})"
