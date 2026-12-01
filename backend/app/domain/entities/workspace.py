"""Workspace entities (DATABASE.md §2, §4.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class WorkspaceStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    MISSING = "missing"  # registry entry whose folder/database is gone (detected, never auto-deleted)


@dataclass(frozen=True, slots=True)
class Workspace:
    id: str
    name: str
    status: WorkspaceStatus
    schema_revision: str | None
    created_at: datetime
    last_opened_at: datetime | None
    # Only known once workspace.db has been opened; None for missing workspaces.
    revision: int | None = None


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    """What the open/recovery step found and repaired (API_CONTRACTS.md §5 ``RecoveryReport``)."""

    migrated_from: str | None
    migrated_to: str
    interrupted_jobs: tuple[str, ...]
    quick_check_ok: bool
    aborted_saves: tuple[str, ...] = ()  # save_journal ids rolled back (ADR-037)
    interrupted_imports: tuple[str, ...] = ()  # source file ids whose analysis was cut short
