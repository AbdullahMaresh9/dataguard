"""Vault, Path Guard and atomic writes (ADR-004, ADR-017 §7)."""

import stat
import sys
from pathlib import Path

import pytest

from app.domain.errors import FileTooLargeError, PathNotAllowedError, ValidationFailedError
from app.infrastructure.filesystem.atomic import atomic_write_bytes, sha256_of
from app.infrastructure.filesystem.vault import FileVault
from app.security.path_policy import PathGuard


def test_atomic_write_replaces_and_leaves_no_temp(tmp_path: Path) -> None:
    target = tmp_path / "out" / "f.bin"
    atomic_write_bytes(target, b"one")
    written = atomic_write_bytes(target, b"two")
    assert target.read_bytes() == b"two" and written.sha256 == sha256_of(target)
    assert [p.name for p in target.parent.iterdir()] == ["f.bin"]


def test_vault_stores_read_only_by_hash_and_dedupes(tmp_path: Path) -> None:
    vault = FileVault(tmp_path / "ws")
    first = vault.store_original([b"PK\x03\x04", b"data"], "XLSX", max_bytes=1024)
    assert first.relpath == f"vault/originals/{first.sha256}.xlsx" and not first.already_present
    path = vault.path_of(first.relpath)
    assert not path.stat().st_mode & stat.S_IWUSR
    again = vault.store_original([b"PK\x03\x04data"], "xlsx", max_bytes=1024)
    assert again.already_present and again.sha256 == first.sha256
    assert vault.verify(first.relpath, first.sha256)
    assert list((tmp_path / "ws" / "staging").iterdir()) == []


def test_vault_limits(tmp_path: Path) -> None:
    vault = FileVault(tmp_path / "ws")
    with pytest.raises(FileTooLargeError):
        vault.store_original([b"x" * 600, b"x" * 600], "csv", max_bytes=1000)
    with pytest.raises(ValidationFailedError):
        vault.store_original([b"x"], "exe", max_bytes=1000)
    with pytest.raises(ValidationFailedError):
        vault.path_of("../outside.xlsx")
    assert list((tmp_path / "ws" / "staging").iterdir()) == []


def test_path_guard(tmp_path: Path) -> None:
    root = tmp_path / "exports"
    root.mkdir()
    guard = PathGuard([root])
    assert guard.check(root / "a.xlsx") == (root / "a.xlsx").resolve()
    for bad in [
        tmp_path / "other.xlsx",
        Path("relative.xlsx"),
        Path(f"{root}/../x.xlsx"),
        root / "CON.txt",
        root / "a.xlsx:stream",
    ]:
        with pytest.raises(PathNotAllowedError):
            guard.check(bad)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_path_guard_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "exports"
    root.mkdir()
    (root / "link").symlink_to(tmp_path)
    with pytest.raises(PathNotAllowedError):
        PathGuard([root]).check(root / "link" / "x.xlsx")
