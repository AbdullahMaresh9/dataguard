"""Atomic file writes: temp file in the target directory → fsync → os.replace → fsync(dir)."""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class WrittenFile:
    path: Path
    sha256: str
    size: int


def fsync_directory(directory: Path) -> None:
    """Persist a rename on POSIX. Windows has no directory handles for fsync; NTFS journals renames."""
    if os.name != "posix":
        return
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def temp_path_for(target: Path) -> Path:
    return target.parent / f".{target.name}.{secrets.token_hex(6)}.tmp"


def write_stream_to(path: Path, chunks: Iterable[bytes], *, max_bytes: int | None = None) -> WrittenFile:
    """Write ``chunks`` to a *new* file (never overwrites), fsync it and return its digest."""
    h = hashlib.sha256()
    size = 0
    with path.open("xb") as fh:
        for chunk in chunks:
            size += len(chunk)
            if max_bytes is not None and size > max_bytes:
                raise OverflowError(size)
            h.update(chunk)
            fh.write(chunk)
        fh.flush()
        os.fsync(fh.fileno())
    return WrittenFile(path=path, sha256=h.hexdigest(), size=size)


def atomic_write(target: Path, chunks: Iterable[bytes]) -> WrittenFile:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = temp_path_for(target)
    try:
        written = write_stream_to(tmp, chunks)
        tmp.replace(target)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise
    fsync_directory(target.parent)
    return WrittenFile(path=target, sha256=written.sha256, size=written.size)


def atomic_write_bytes(target: Path, data: bytes) -> WrittenFile:
    return atomic_write(target, [data])


def sha256_of(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()
