"""Tamper-evident hash chain for the audit log (ADR-022).

``entry_hash = SHA-256(prev_hash || canonical_json(entry))``. The canonical form is stable across
platforms: sorted keys, no insignificant whitespace, UTF-8 without ASCII escaping.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict
from enum import Enum
from typing import Any

from app.domain.entities.audit import AuditChainVerification, AuditEntry, AuditEvent

GENESIS_HASH = "0" * 64


def _plain(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


def canonical_payload(entry_id: str, seq: int, at: str, event: AuditEvent) -> bytes:
    body = {"id": entry_id, "seq": seq, "at": at, **{k: _plain(v) for k, v in asdict(event).items()}}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_entry_hash(prev_hash: str, entry_id: str, seq: int, at: str, event: AuditEvent) -> str:
    h = hashlib.sha256()
    h.update(prev_hash.encode("ascii"))
    h.update(canonical_payload(entry_id, seq, at, event))
    return h.hexdigest()


def verify_chain(entries: Iterable[AuditEntry]) -> AuditChainVerification:
    """Verify ordering, linkage and every hash. Stops at the first broken entry."""
    expected_prev = GENESIS_HASH
    expected_seq = 1
    checked = 0
    for e in entries:
        recomputed = compute_entry_hash(e.prev_hash, e.id, e.seq, e.at, e.event)
        if e.seq != expected_seq or e.prev_hash != expected_prev or recomputed != e.entry_hash:
            return AuditChainVerification(valid=False, checked=checked, first_broken_seq=e.seq)
        checked += 1
        expected_prev = e.entry_hash
        expected_seq += 1
    return AuditChainVerification(valid=True, checked=checked, first_broken_seq=None)
