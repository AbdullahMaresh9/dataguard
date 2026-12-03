"""Draws ``DataGuardExcel.ico`` (shield + check mark) with the standard library only.

    python packaging/assets/make_icon.py

The icon is committed; run this only to change it. Sizes 16–256 px, PNG-compressed entries
(supported by Windows Vista and later), anti-aliased with 4x4 supersampling.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

SIZES = (16, 24, 32, 48, 64, 128, 256)
TOP = (20, 184, 166)  # teal-500
BOTTOM = (15, 118, 110)  # teal-700
CHECK = (255, 255, 255)
SS = 4


def _bezier(p0: tuple[float, float], c: tuple[float, float], p1: tuple[float, float], n: int = 24):
    for i in range(1, n + 1):
        t = i / n
        yield (
            (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t**2 * p1[0],
            (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t**2 * p1[1],
        )


def _shield() -> list[tuple[float, float]]:
    pts = [(0.14, 0.17), (0.5, 0.05), (0.86, 0.17), (0.86, 0.48)]
    pts += list(_bezier((0.86, 0.48), (0.84, 0.80), (0.5, 0.96)))
    pts += list(_bezier((0.5, 0.96), (0.16, 0.80), (0.14, 0.48)))
    return pts


SHIELD = _shield()
CHECK_LINE = [(0.31, 0.52), (0.45, 0.66), (0.71, 0.37)]
CHECK_HALF_WIDTH = 0.065


def _inside(poly: list[tuple[float, float]], x: float, y: float) -> bool:
    inside = False
    j = len(poly) - 1
    for i, (xi, yi) in enumerate(poly):
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _near_check(x: float, y: float) -> bool:
    for (ax, ay), (bx, by) in zip(CHECK_LINE, CHECK_LINE[1:], strict=False):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        px, py = ax + t * dx - x, ay + t * dy - y
        if px * px + py * py <= CHECK_HALF_WIDTH**2:
            return True
    return False


def render(size: int) -> bytes:
    rows = bytearray()
    for py in range(size):
        rows.append(0)  # PNG filter: none
        for px in range(size):
            cover = check = 0
            for sy in range(SS):
                for sx in range(SS):
                    x, y = (px + (sx + 0.5) / SS) / size, (py + (sy + 0.5) / SS) / size
                    if _inside(SHIELD, x, y):
                        cover += 1
                        check += _near_check(x, y)
            n = SS * SS
            if cover == 0:
                rows += b"\0\0\0\0"
                continue
            t = py / max(size - 1, 1)
            base = [round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM, strict=True)]
            k = check / cover
            rgb = [round(c * (1 - k) + w * k) for c, w in zip(base, CHECK, strict=True)]
            rows += bytes([*rgb, round(255 * cover / n)])
    return _png(size, bytes(rows))


def _png(size: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def ico(images: dict[int, bytes]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, png in images.items():
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(blobs))
        blobs += png
    return header + entries + blobs


def main() -> None:
    here = Path(__file__).resolve().parent
    images = {size: render(size) for size in SIZES}
    (here / "DataGuardExcel.ico").write_bytes(ico(images))
    (here / "DataGuardExcel-256.png").write_bytes(images[256])


if __name__ == "__main__":
    main()
