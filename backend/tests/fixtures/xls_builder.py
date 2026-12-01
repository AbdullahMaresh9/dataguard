"""Minimal genuine legacy ``.xls`` writer for tests (no xlwt dependency).

Writes a BIFF8 ``Workbook`` stream inside an OLE2/CFB container (MS-CFB v3, 512-byte sectors,
no mini stream: the stream is padded past the 4096-byte cutoff). Supports shared strings
(Unicode, so Arabic works), numbers, booleans and dates (built-in format 14) — enough for the
read-only XLS path. Cell values: ``str`` | ``float``/``int`` | ``bool`` | ``datetime.date`` | ``None``.
"""

from __future__ import annotations

import datetime as dt
import struct
from collections.abc import Sequence
from pathlib import Path

FREESECT, ENDOFCHAIN, FATSECT, NOSTREAM = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFF
Value = str | float | int | bool | dt.date | None


def _rec(kind: int, data: bytes) -> bytes:
    return struct.pack("<HH", kind, len(data)) + data


def _bof(dt_kind: int) -> bytes:
    return _rec(0x0809, struct.pack("<HHHHII", 0x0600, dt_kind, 0x0DBB, 0x07CC, 0, 6))


def _xf(ifmt: int, style: bool) -> bytes:
    flags = 0xFFF5 if style else 0x0001  # style XF / cell XF (locked) with parent 0
    return _rec(0x00E0, struct.pack("<HHH", 0, ifmt, flags) + b"\x20\x00" + b"\x00" * 12)


def _font() -> bytes:
    name = "Arial".encode("utf-16-le")
    return _rec(0x0031, struct.pack("<HHHHHBBBB", 200, 0, 0x7FFF, 400, 0, 0, 0, 0, 0) + bytes([5, 1]) + name)


def _biff_stream(sheets: Sequence[tuple[str, Sequence[Sequence[Value]]]]) -> bytes:
    strings: list[str] = []
    index: dict[str, int] = {}
    for _name, rows in sheets:
        for row in rows:
            for v in row:
                if isinstance(v, str) and v not in index:
                    index[v] = len(strings)
                    strings.append(v)
    total = sum(1 for _n, rows in sheets for row in rows for v in row if isinstance(v, str))
    sst = struct.pack("<II", total, len(strings)) + b"".join(
        struct.pack("<HB", len(s), 1) + s.encode("utf-16-le") for s in strings
    )
    assert len(sst) < 8224, "fixture too large for a single SST record"
    head = _bof(0x0005) + _rec(0x0042, struct.pack("<H", 1200)) + _rec(0x0022, struct.pack("<H", 0))
    head += b"".join(_font() for _ in range(5))
    # 16 style XFs + cell XF 15 (General) is customary; we use 15 = General, 16 = date (fmt 14).
    xfs = b"".join(_xf(0, True) for _ in range(15)) + _xf(0, False) + _xf(14, False)
    sheet_streams = [_sheet(rows, index) for _name, rows in sheets]
    bound_len = [4 + 6 + 2 + 2 * len(name) for name, _rows in sheets]
    globals_len = len(head) + len(xfs) + sum(bound_len) + 4 + len(sst) + 4
    out = head + xfs
    offset = globals_len
    for (name, _rows), stream in zip(sheets, sheet_streams, strict=True):
        out += _rec(
            0x0085, struct.pack("<IBB", offset, 0, 0) + bytes([len(name), 1]) + name.encode("utf-16-le")
        )
        offset += len(stream)
    out += _rec(0x00FC, sst) + _rec(0x000A, b"")
    assert len(out) == globals_len
    return out + b"".join(sheet_streams)


def _sheet(rows: Sequence[Sequence[Value]], index: dict[str, int]) -> bytes:
    n_cols = max((len(r) for r in rows), default=0)
    out = _bof(0x0010) + _rec(0x0200, struct.pack("<IIHHH", 0, len(rows), 0, n_cols, 0))
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v is None:
                continue
            if isinstance(v, bool):
                out += _rec(0x0205, struct.pack("<HHHBB", r, c, 15, int(v), 0))
            elif isinstance(v, str):
                out += _rec(0x00FD, struct.pack("<HHHI", r, c, 15, index[v]))
            elif isinstance(v, dt.date):
                serial = (v - dt.date(1899, 12, 30)).days
                out += _rec(0x0203, struct.pack("<HHHd", r, c, 16, float(serial)))
            else:
                out += _rec(0x0203, struct.pack("<HHHd", r, c, 15, float(v)))
    return out + _rec(0x000A, b"")


def _dir_entry(name: str, kind: int, child: int, start: int, size: int) -> bytes:
    raw = name.encode("utf-16-le") + b"\x00\x00" if name else b""
    return (
        raw.ljust(64, b"\x00")
        + struct.pack("<HBB", len(raw), kind, 1 if kind else 0)
        + struct.pack("<III", NOSTREAM, NOSTREAM, child)
        + b"\x00" * 16
        + struct.pack("<I", 0)
        + b"\x00" * 16
        + struct.pack("<IQ", start, size)
    )


def write_xls(path: Path, sheets: Sequence[tuple[str, Sequence[Sequence[Value]]]]) -> Path:
    stream = _biff_stream(sheets)
    size = len(stream)
    padded = stream.ljust(max(4096, -(-size // 512) * 512), b"\x00")
    n_stream = len(padded) // 512
    assert n_stream + 2 <= 128, "fixture too large for a single FAT sector"
    fat = [FATSECT, ENDOFCHAIN] + [3 + i for i in range(n_stream - 1)] + [ENDOFCHAIN]
    fat += [FREESECT] * (128 - len(fat))
    directory = (
        _dir_entry("Root Entry", 5, 1, ENDOFCHAIN, 0)
        + _dir_entry("Workbook", 2, NOSTREAM, 2, len(padded))
        + _dir_entry("", 0, NOSTREAM, 0, 0) * 2
    )
    header = (
        bytes.fromhex("D0CF11E0A1B11AE1")
        + b"\x00" * 16
        + struct.pack("<HHHHH", 0x003E, 0x0003, 0xFFFE, 9, 6)
        + b"\x00" * 6
        + struct.pack("<IIIIIIIII", 0, 1, 1, 0, 4096, ENDOFCHAIN, 0, ENDOFCHAIN, 0)
        + struct.pack("<I", 0)
        + struct.pack("<I", FREESECT) * 108
    )
    assert len(header) == 512 and len(directory) == 512
    path.write_bytes(header + struct.pack("<128I", *fat) + directory + padded)
    return path


def legacy_students(path: Path) -> Path:
    return write_xls(
        path,
        [
            (
                "الطلاب",
                [
                    ["الرقم", "الاسم", "المبلغ", "التاريخ", "نشط"],
                    ["1001", "أحمد علي", 150.5, dt.date(2024, 3, 1), True],
                    ["1002", "فاطمة محمد", 0, dt.date(2024, 12, 31), False],
                    ["1003", "Omar", 42, None, True],
                ],
            ),
            ("Notes", [["note"], [7]]),
        ],
    )
