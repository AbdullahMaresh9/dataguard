"""Build ``DataGuardExcel.ico`` and ``DataGuardExcel-256.png`` from the brand logo.

    python packaging/assets/make_icon.py

The icon is committed; run this only to change it. The source is the provided
brand logo (``brand-logo.png`` in this folder). Requires Pillow.
Sizes 16–256 px are embedded; the logo is fitted with padding so it stays
legible at small sizes without distorting its proportions.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

SIZES = (16, 24, 32, 48, 64, 128, 256)
PAD_FRAC = 0.10  # fraction of the tile left as margin around the logo


def _content_crop(im: Image.Image) -> Image.Image:
    a = np.asarray(im)
    al = a[..., 3]
    ys, xs = np.nonzero(al > 12)
    if len(xs) == 0:
        return im
    pad = int((xs.max() - xs.min()) * 0.04)
    x0 = max(0, xs.min() - pad)
    x1 = min(im.width, xs.max() + pad)
    y0 = max(0, ys.min() - pad)
    y1 = min(im.height, ys.max() + pad)
    return im.crop((x0, y0, x1, y1))


def _fitted(size: int, logo: Image.Image) -> Image.Image:
    w, h = logo.size
    inner = int(round(size * (1 - 2 * PAD_FRAC)))
    scale = inner / max(w, h)
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    res = logo.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(res, ((size - nw) // 2, (size - nh) // 2))
    return canvas


def main() -> None:
    here = Path(__file__).resolve().parent
    src = here / "brand-logo.png"
    logo = _content_crop(Image.open(src).convert("RGBA"))
    frames = {s: _fitted(s, logo) for s in SIZES}
    # The base image must be the largest; list every size so PIL embeds each
    # frame directly instead of resizing the 16px one up.
    order = sorted(SIZES, reverse=True)
    imgs = [frames[s] for s in order]
    imgs[0].save(
        here / "DataGuardExcel.ico",
        format="ICO",
        sizes=[(s, s) for s in order],
        append_images=imgs[1:],
    )
    frames[256].save(here / "DataGuardExcel-256.png")
    print("wrote", here / "DataGuardExcel.ico", "and DataGuardExcel-256.png")


if __name__ == "__main__":
    main()
