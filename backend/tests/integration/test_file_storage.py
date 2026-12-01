"""Vault, workspace file layout and boot-time sweep (ADR-004, DATABASE.md §7, EXCEL_PRESERVATION.md §8)."""

from __future__ import annotations

import gzip
import json
import stat
from pathlib import Path

import pytest

from app.domain.errors import FileTooLargeError, IntegrityViolationError, ValidationFailedError
from app.infrastructure.filesystem.vault import FileVault
from app.infrastructure.filesystem.workspace_files import LocalWorkspaceFiles
from tests.fixtures import factory
from tests.integrity.test_save_faults import _fresh_client, _login
from tests.support import API, create_ws, edit, import_file, save, sha256, worksheets, ws_root


def chunks(data: bytes, size: int = 7) -> list[bytes]:
    return [data[i : i + size] for i in range(0, len(data), size)]


# ------------------------------------------------------------------------------------- vault
def test_vault_stores_read_only_by_hash_and_dedupes(tmp_path: Path) -> None:
    vault = FileVault(tmp_path)
    first = vault.store_original(chunks(b"hello workbook"), "XLSX", max_bytes=1000)
    assert first.relpath == f"vault/originals/{first.sha256}.xlsx" and not first.already_present
    path = tmp_path / first.relpath
    assert not path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
    again = vault.store_original(chunks(b"hello workbook"), "xlsx", max_bytes=1000)
    assert again.already_present and again.relpath == first.relpath
    assert vault.verify(first.relpath, first.sha256)
    assert list((tmp_path / "staging").iterdir()) == []  # staged copies are always consumed


def test_vault_rejects_oversize_and_bad_extension_without_leftovers(tmp_path: Path) -> None:
    vault = FileVault(tmp_path)
    with pytest.raises(FileTooLargeError):
        vault.store_original(chunks(b"x" * 100), "xlsx", max_bytes=50)
    with pytest.raises(ValidationFailedError):
        vault.store_original(chunks(b"abc"), "exe", max_bytes=50)
    assert not (tmp_path / "vault" / "originals").exists() or not any((tmp_path / "vault").rglob("*.*"))
    assert list((tmp_path / "staging").iterdir()) == []


def test_vault_detects_a_corrupted_existing_original(tmp_path: Path) -> None:
    vault = FileVault(tmp_path)
    stored = vault.store_original(chunks(b"original bytes"), "csv", max_bytes=1000)
    path = tmp_path / stored.relpath
    path.chmod(0o600)
    path.write_bytes(b"tampered")
    assert not vault.verify(stored.relpath, stored.sha256)
    with pytest.raises(IntegrityViolationError):
        vault.store_original(chunks(b"original bytes"), "csv", max_bytes=1000)


def test_vault_paths_cannot_escape(tmp_path: Path) -> None:
    vault = FileVault(tmp_path)
    for bad in ("../outside.xlsx", "versions/x.xlsx", "vault/../workspace.db"):
        with pytest.raises(ValidationFailedError):
            vault.path_of(bad)


# --------------------------------------------------------------------------- workspace files
def test_workspace_files_confine_paths_and_derived_dirs(tmp_path: Path) -> None:
    files = LocalWorkspaceFiles(lambda _ws: tmp_path)
    with pytest.raises(ValidationFailedError):
        files.path("w", "../../etc/passwd")
    with pytest.raises(ValidationFailedError):
        files.delete_derived("w", "vault/originals/abc.xlsx")  # originals are never "derived"
    with pytest.raises(ValidationFailedError):
        files.delete_derived("w", "workspace.db")
    rel, sha = files.write_manifest("w", "V1", {"b": 1, "a": "عربي"})
    assert rel == "manifests/V1.json.gz"
    raw = (tmp_path / rel).read_bytes()
    assert json.loads(gzip.decompress(raw)) == {"a": "عربي", "b": 1}
    assert files.sha256("w", rel) == sha
    again, sha2 = files.write_manifest("w", "V1", {"a": "عربي", "b": 1})
    assert (again, sha2) == (rel, sha)  # deterministic: sorted keys, mtime=0


def test_promote_never_overwrites_an_existing_version(tmp_path: Path) -> None:
    files = LocalWorkspaceFiles(lambda _ws: tmp_path)
    (tmp_path / "staging").mkdir()
    (tmp_path / "versions" / "F").mkdir(parents=True)
    (tmp_path / "staging" / "s.xlsx.tmp").write_bytes(b"new")
    (tmp_path / "versions" / "F" / "v0002.xlsx").write_bytes(b"old")
    with pytest.raises(IntegrityViolationError):
        files.promote("w", "staging/s.xlsx.tmp", "versions/F/v0002.xlsx")
    assert (tmp_path / "versions" / "F" / "v0002.xlsx").read_bytes() == b"old"


# ------------------------------------------------------------------------ boot-time sweep
def test_reopen_sweeps_orphans_but_never_touches_vault_or_live_files(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    client, auth = _fresh_client(data_dir)
    with client:
        _login(client, auth)
        ws = create_ws(client)
        file = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
        sheet = worksheets(client, file["id"])[0]
        edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "x"})
        assert save(client, file["id"])["status"] == "succeeded"
    root = ws_root(data_dir, ws)
    live = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    vault_files = {p: sha256(p) for p in (root / "vault").rglob("*") if p.is_file()}
    orphans = [
        root / "versions" / file["id"] / "v0099.xlsx",
        root / "versions" / "GHOST" / "v0001.xlsx",
        root / "manifests" / "GHOST.json.gz",
        root / "staging" / "upload.bin.tmp",
        root / "staging" / "SAVE.xlsx.tmp",
    ]
    for o in orphans:
        o.parent.mkdir(parents=True, exist_ok=True)
        o.write_bytes(b"orphan")
    stray_original = root / "vault" / "originals" / "stray.xlsx"
    stray_original.write_bytes(b"keep me")
    stray_original.chmod(0o444)

    client, auth = _fresh_client(data_dir)
    with client:
        _login(client, auth)
        opened = client.post(f"{API}/workspaces/{ws}/open")
        assert opened.status_code == 200, opened.text
        assert opened.json()["recovery"]["abortedSaves"] == []
    assert not any(o.exists() for o in orphans)
    after = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert after == sorted([*live, stray_original.relative_to(root).as_posix()])
    assert all(sha256(p) == h for p, h in vault_files.items())
    assert stray_original.read_bytes() == b"keep me"
