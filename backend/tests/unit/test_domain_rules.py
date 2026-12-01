from dataclasses import replace

import pytest

from app.domain.entities.audit import AuditEntry, AuditEvent
from app.domain.errors import ValidationFailedError
from app.domain.rules.audit_chain import GENESIS_HASH, canonical_payload, compute_entry_hash, verify_chain
from app.domain.rules.naming import MAX_WORKSPACE_NAME_LENGTH, normalize_workspace_name


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  مساحة   الطلاب ", "مساحة الطلاب"),
        ("Cafe\u0301", "Café"),  # NFC
        ("a\tb\nc", "a b c"),
    ],
)
def test_name_normalization(raw: str, expected: str) -> None:
    assert normalize_workspace_name(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "a\u200bb", "x\u202ey", "a" * (MAX_WORKSPACE_NAME_LENGTH + 1)])
def test_invalid_names_rejected(raw: str) -> None:
    with pytest.raises(ValidationFailedError):
        normalize_workspace_name(raw)


def _chain(n: int) -> list[AuditEntry]:
    entries: list[AuditEntry] = []
    prev = GENESIS_HASH
    for seq in range(1, n + 1):
        ev = AuditEvent(event_type="t", new_value=f"قيمة {seq}")
        at = f"2026-12-01T00:00:{seq:02d}.000Z"
        h = compute_entry_hash(prev, f"id{seq}", seq, at, ev)
        entries.append(AuditEntry(id=f"id{seq}", seq=seq, at=at, event=ev, prev_hash=prev, entry_hash=h))
        prev = h
    return entries


def test_canonical_payload_is_stable_and_utf8() -> None:
    ev = AuditEvent(event_type="t", new_value="مرحبا")
    a = canonical_payload("x", 1, "t0", ev)
    assert a == canonical_payload("x", 1, "t0", ev)
    assert "مرحبا".encode() in a


def test_valid_chain_verifies() -> None:
    result = verify_chain(_chain(5))
    assert result.valid and result.checked == 5 and result.first_broken_seq is None


def test_modified_entry_detected() -> None:
    entries = _chain(5)
    entries[2] = replace(entries[2], event=replace(entries[2].event, new_value="مزور"))
    result = verify_chain(entries)
    assert not result.valid and result.first_broken_seq == 3


def test_deleted_middle_entry_detected() -> None:
    entries = _chain(5)
    del entries[1]
    assert verify_chain(entries).first_broken_seq == 3
