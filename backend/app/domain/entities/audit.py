"""Audit log entities (ADR-022, DATABASE.md §4.7)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class AuditResult(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"


class RollbackStatus(StrEnum):
    NONE = "none"
    REVERTED = "reverted"
    ROLLED_BACK = "rolled_back"


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """An event to append. Hash-chain fields are computed by the store."""

    event_type: str
    actor: str = "local-user"
    result: AuditResult = AuditResult.SUCCESS
    reason: str | None = None
    detail: dict[str, str | int | bool | None] | None = None
    operation_id: str | None = None
    source_file_id: str | None = None
    worksheet_name: str | None = None
    location: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    approval_status: str | None = None
    rollback_status: RollbackStatus = RollbackStatus.NONE


@dataclass(frozen=True, slots=True)
class AuditEntry:
    id: str
    seq: int
    at: str  # ISO-8601 UTC, exactly as hashed
    event: AuditEvent
    prev_hash: str
    entry_hash: str


@dataclass(frozen=True, slots=True)
class AuditChainVerification:
    valid: bool
    checked: int
    first_broken_seq: int | None


@dataclass(frozen=True, slots=True)
class AuditFilter:
    """Audit-log page filters (API_CONTRACTS.md §12). Bounds are normalised UTC ISO strings:
    ``at_from`` inclusive, ``at_before`` exclusive. ``event_type`` ending in ``*`` is a prefix."""

    at_from: str | None = None
    at_before: str | None = None
    file_id: str | None = None
    operation_id: str | None = None
    event_type: str | None = None

    @property
    def empty(self) -> bool:
        return not any((self.at_from, self.at_before, self.file_id, self.operation_id, self.event_type))
