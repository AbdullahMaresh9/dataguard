"""Streaming worksheet scanner (lxml iterparse) — EXCEL_PRESERVATION.md §3 step S6, §5.

Yields one ``RawRow`` per ``<row>`` with the literal XML-level cell data and a row fingerprint
over the canonical (exclusive C14N) form of the row content; everything outside ``<sheetData>`` is hashed
into ``non_data_sha256`` and summarised into ``features``. Memory stays flat: each row is cleared
after it has been yielded.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from collections.abc import Container, Iterator
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from app.domain.errors import CorruptFileError
from app.domain.value_objects.cell import column_index, column_letter
from app.infrastructure.excel.ooxml import R_ID, string_item_text
from app.infrastructure.excel.xmlsafe import iterparse, local

X14_CF = "{78C0D931-6437-407d-A8EE-F0AAD7539E65}"
X14_DV = "{CCE6A557-97BC-4b89-ADB6-D9C93CAAB3DF}"
SPARKLINES = "{05C60535-1F16-4fd2-B633-F4F36F0B64E0}"


@dataclass(slots=True)
class RawCell:
    row: int
    col: int
    ref: str
    t: str | None
    s: int | None
    f_text: str | None
    f_attrs: dict[str, str] | None
    v: str | None
    inline: tuple[str, bool] | None  # (text, rich) for t="inlineStr"
    key: bytes  # exclusive-C14N of the cell (only with ``cell_keys=True``, otherwise b"")
    explicit_ref: bool
    has_vm: bool = False
    has_cm: bool = False

    @property
    def formula_kind(self) -> str | None:
        if self.f_attrs is None:
            return None
        return self.f_attrs.get("t", "normal")


@dataclass(slots=True)
class RawRow:
    r: int
    explicit_r: bool
    props_key: bytes  # row attributes except ``spans`` (a rendering hint the writer may widen)
    cells: list[RawCell]
    fingerprint: str


@dataclass(slots=True)
class SheetSummary:
    non_data_sha256: str = ""
    row_props_sha256: str = ""
    row_count: int = 0
    max_row: int = 0
    max_col: int = 0
    dimension: str | None = None
    formula_count: int = 0
    shared_formula_count: int = 0
    shared_masters: list[str] = field(default_factory=list)
    shared_ranges: list[str] = field(default_factory=list)  # the master's ref="D2:D4" (dependents inside)
    array_formula_count: int = 0
    array_ranges: list[str] = field(default_factory=list)
    implicit_refs: bool = False
    rich_text_cells: int = 0
    long_numbers: int = 0
    features: dict[str, Any] = field(default_factory=dict)
    fingerprints: list[tuple[int, str]] = field(default_factory=list)


_LOCAL: dict[object, str] = {}


def _local(tag: object) -> str:
    """``local`` memoised per distinct tag (a handful per part, millions of lookups)."""
    name = _LOCAL.get(tag)
    if name is None:
        name = local(tag)
        if len(_LOCAL) < 4096:
            _LOCAL[tag] = name
    return name


_REF = re.compile(r"\$?([A-Za-z]+)\$?([0-9]+)")
_COLS: dict[str, int] = {}


def _split(ref: str) -> tuple[int, int]:
    """``split_ref`` with the column letters memoised (the same few letters repeat on every row)."""
    m = _REF.fullmatch(ref)
    if m is None:
        raise ValueError(ref)
    letters = m.group(1)
    col = _COLS.get(letters)
    if col is None:
        col = column_index(letters)
        if len(_COLS) < 20_000:
            _COLS[letters] = col
    return int(m.group(2)), col


def _c14n(el: Any) -> bytes:
    return bytes(etree.tostring(el, method="c14n", exclusive=True, with_tail=False))


class SheetScanner:
    """One pass over a worksheet part. Iterate ``rows()`` fully, then read ``summary``.

    ``decode_rows`` limits cell decoding to the given row numbers (``None`` = every row). Rows
    outside it are yielded with an empty ``cells`` list but the same fingerprint and properties,
    and still feed the formula summary; this is what the post-write verifier uses for the
    untouched rows. ``cell_keys`` adds the canonical per-cell serialisation (``RawCell.key``).

    Row fingerprint: ``SHA-256("r" ‖ row ‖ 0x1e ‖ exclusive-C14N(row element without attributes))``;
    the row attributes are compared separately through ``props_key``.
    """

    def __init__(
        self,
        zf: zipfile.ZipFile,
        part: str,
        *,
        keep_fingerprints: bool = True,
        decode_rows: Container[int] | None = None,
        cell_keys: bool = False,
    ) -> None:
        self._zf = zf
        self._part = part
        self._keep_fp = keep_fingerprints
        self._decode = decode_rows
        self._cell_keys = cell_keys
        self.summary = SheetSummary()

    def rows(self) -> Iterator[RawRow]:
        s = self.summary
        nd = hashlib.sha256()
        props = hashlib.sha256()
        feats: dict[str, Any] = {}
        root: Any = None
        prev_r = 0
        try:
            with self._zf.open(self._part) as fh:
                # Only ``row`` end events reach Python; everything outside ``sheetData`` stays in the
                # (small) tree and is hashed once the part has been read.
                context = iterparse(fh, self._part, events=("end",), tag="{*}row")
                for _ev, el in context:
                    parent = el.getparent()
                    if root is None:
                        root = el.getroottree().getroot()
                    if parent is None or _local(parent.tag) != "sheetData" or parent.getparent() is not root:
                        continue  # a ``row`` nested inside some other element: not sheet data
                    row = self._row(el, prev_r)
                    prev_r = row.r
                    props.update(str(row.r).encode() + b"\x1e" + row.props_key + b"\x1e")
                    s.row_count += 1
                    if self._keep_fp:
                        s.fingerprints.append((row.r, row.fingerprint))
                    el.clear()
                    while el.getprevious() is not None:
                        del parent[0]
                    yield row
                root = context.root
                if root is None:
                    raise CorruptFileError("empty worksheet XML", {"part": self._part})
                nd.update(repr(sorted(root.attrib.items())).encode())
                nd.update(repr(sorted((k or "", v) for k, v in root.nsmap.items())).encode())
                for child in root:
                    name = _local(child.tag)
                    if name != "sheetData":
                        nd.update(etree.tostring(child, method="c14n", with_tail=False))
                        _collect(child, name, feats, s)
        except etree.XMLSyntaxError as exc:
            raise CorruptFileError("invalid worksheet XML", {"part": self._part}) from exc
        s.non_data_sha256 = nd.hexdigest()
        s.row_props_sha256 = props.hexdigest()
        s.features = feats

    def _row(self, el: Any, prev_r: int) -> RawRow:
        s = self.summary
        r_attr = el.get("r")
        explicit = r_attr is not None and r_attr.isdigit()
        r = int(r_attr) if explicit and r_attr is not None else prev_r + 1
        if not explicit:
            s.implicit_refs = True
        attrs = sorted((k, v) for k, v in el.attrib.items() if k != "spans")
        props_key = repr(attrs).encode()
        cells: list[RawCell] = []
        if self._decode is None or r in self._decode:
            prev_col = 0
            for c in el:
                if _local(c.tag) == "c":
                    cell = self._cell(c, r, prev_col)
                    prev_col = cell.col
                    cells.append(cell)
            if cells:
                s.max_row = max(s.max_row, r)
                s.max_col = max(s.max_col, cells[-1].col)
        else:
            self._light_row(el, r)
        el.attrib.clear()
        h = hashlib.sha256(b"r" + str(r).encode() + b"\x1e")
        h.update(_c14n(el))
        return RawRow(r=r, explicit_r=explicit, props_key=props_key, cells=cells, fingerprint=h.hexdigest())

    def _light_row(self, el: Any, r: int) -> None:
        """Summary bookkeeping for an undecoded row, equal to what decoding would have counted."""
        s = self.summary
        last = None
        for c in el:
            if _local(c.tag) != "c":
                continue
            last = c
            if c.get("r") is None:
                s.implicit_refs = True
        if last is not None:
            s.max_row = max(s.max_row, r)
            ref = last.get("r")
            if ref is not None:
                try:
                    s.max_col = max(s.max_col, _split(ref)[1])
                except ValueError as exc:
                    raise CorruptFileError("invalid cell reference", {"part": self._part}) from exc
        for f in el.iter("{*}f"):
            c = f.getparent()
            if c.getparent() is el and _local(c.tag) == "c":
                self._count_formula(f.get("t"), f.get("ref"), c.get("r") or "")
        for v in el.iter("{*}v"):
            text = v.text
            if text is not None and len(text) > 15:
                c = v.getparent()
                if c.get("t") in (None, "n") and _significant_digits(text) > 15:
                    s.long_numbers += 1
        counted: Any = None
        for run in el.iter("{*}r"):
            is_el = run.getparent()
            if is_el is not counted and _local(is_el.tag) == "is":
                counted = is_el
                s.rich_text_cells += 1

    def _count_formula(self, kind: str | None, ref_attr: str | None, ref: str) -> None:
        s = self.summary
        s.formula_count += 1
        if kind == "shared":
            s.shared_formula_count += 1
            if ref_attr is not None:
                s.shared_masters.append(ref)
                s.shared_ranges.append(ref_attr)
        elif kind == "array":
            s.array_formula_count += 1
            s.array_ranges.append(ref_attr or ref)

    def _cell(self, c: Any, r: int, prev_col: int) -> RawCell:
        s = self.summary
        ref = c.get("r")
        explicit = ref is not None
        if ref is not None:
            try:
                row_no, col = _split(ref)
            except ValueError as exc:
                raise CorruptFileError("invalid cell reference", {"part": self._part}) from exc
            if row_no != r:
                raise CorruptFileError("cell outside its row", {"part": self._part})
        else:
            col = prev_col + 1
            ref = f"{column_letter(col)}{r}"
            s.implicit_refs = True
        t = c.get("t")
        s_attr = c.get("s")
        style = int(s_attr) if s_attr and s_attr.isdigit() else None
        f_text: str | None = None
        f_attrs: dict[str, str] | None = None
        v: str | None = None
        inline: tuple[str, bool] | None = None
        for child in c:
            cname = _local(child.tag)
            if cname == "v":
                v = child.text or ""
            elif cname == "f":
                f_text = child.text or ""
                f_attrs = {local(k): val for k, val in child.attrib.items()}
                self._count_formula(f_attrs.get("t"), f_attrs.get("ref"), ref)
            elif cname == "is":
                inline = string_item_text(child)
        if inline is not None and inline[1]:
            s.rich_text_cells += 1
        if v is not None and t in (None, "n") and _significant_digits(v) > 15:
            s.long_numbers += 1
        return RawCell(
            row=r,
            col=col,
            ref=ref,
            t=t,
            s=style,
            f_text=f_text,
            f_attrs=f_attrs,
            v=v,
            inline=inline,
            key=_c14n(c) if self._cell_keys else b"",
            explicit_ref=explicit,
            has_vm=c.get("vm") is not None,
            has_cm=c.get("cm") is not None,
        )


def _significant_digits(v: str) -> int:
    mantissa = v.lstrip("-+").split("e", 1)[0].split("E", 1)[0].replace(".", "").lstrip("0")
    return len(mantissa.rstrip("0")) if "." in v else len(mantissa)


def _collect(el: Any, name: str, feats: dict[str, Any], s: SheetSummary) -> None:
    """Summarise a non-data worksheet element into the manifest feature map (§5)."""
    if name == "dimension":
        s.dimension = el.get("ref")
    elif name == "sheetPr":
        feats["sheetPr"] = {local(k): v for k, v in el.attrib.items()}
    elif name == "sheetViews":
        for view in el:
            if local(view.tag) != "sheetView":
                continue
            feats["rightToLeft"] = view.get("rightToLeft", "0") in ("1", "true")
            for pane in view:
                if local(pane.tag) == "pane":
                    feats["pane"] = {k: pane.get(k) for k in ("xSplit", "ySplit", "state") if pane.get(k)}
            break
    elif name == "cols":
        cols = []
        for col in el:
            if local(col.tag) != "col":
                continue
            cols.append(
                {
                    "min": int(col.get("min", "0")),
                    "max": int(col.get("max", "0")),
                    "hidden": col.get("hidden", "0") in ("1", "true"),
                    "style": int(col.get("style")) if (col.get("style") or "").isdigit() else None,
                    "width": col.get("width"),
                }
            )
        feats["cols"] = cols
    elif name == "sheetProtection":
        feats["protected"] = el.get("sheet", "0") in ("1", "true")
    elif name == "mergeCells":
        feats["mergeCells"] = [m.get("ref", "") for m in el if local(m.tag) == "mergeCell"]
    elif name == "conditionalFormatting":
        feats.setdefault("conditionalFormatting", []).append(el.get("sqref", ""))
    elif name == "dataValidations":
        feats["dataValidations"] = [d.get("sqref", "") for d in el if local(d.tag) == "dataValidation"]
    elif name == "autoFilter":
        feats["autoFilter"] = el.get("ref", "")
    elif name == "hyperlinks":
        feats["hyperlinks"] = sum(1 for h in el if local(h.tag) == "hyperlink")
    elif name == "tableParts":
        feats["tableRelIds"] = [t.get(R_ID, "") for t in el if local(t.tag) == "tablePart"]
    elif name in ("drawing", "legacyDrawing", "legacyDrawingHF", "picture", "oleObjects", "controls"):
        feats[name] = True
    elif name == "extLst":
        uris = [x.get("uri", "") for x in el if local(x.tag) == "ext"]
        feats["extUris"] = uris
        if X14_CF in uris:
            feats["x14ConditionalFormatting"] = True
        if X14_DV in uris:
            feats["x14DataValidation"] = True
        if SPARKLINES in uris:
            feats["sparklines"] = True
