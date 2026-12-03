"""Structural writer: delete whole rows or columns of one worksheet (safe mode).

Same byte-splicing approach as the surgical patch writer (EXCEL_PRESERVATION.md §7.1): only the
``<row>``/``<c>`` elements after the deleted indexes are renumbered, and only the attributes that
hold a position are rewritten (merged ranges, conditional formatting and validation ranges, the
autofilter, hyperlinks, page breaks, selections, column widths, defined names). Every other byte
of the part and every other part of the package is copied unchanged.

Anything whose references we cannot move with certainty is a *blocker* and nothing is written:
formulas (anywhere in the workbook), tables, drawings/charts, comments, controls, extension
ranges, conditional-formatting/validation formulas, defined names that are formulas, other parts
that point at the sheet by name (charts, pivots, other sheets). ``plan_structure`` is the dry run
used by the preview; ``write_structure`` runs the same code and refuses when it finds a blocker.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import os
import re
import shutil
import zipfile
from bisect import bisect_left
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import openpyxl

from app.domain.entities.structure import Axis, StructureReport, StructureSpec
from app.domain.errors import CorruptFileError, PreservationRiskBlockedError, VerificationFailedError
from app.domain.rules.structure import (
    StructureBlockedError,
    shift_area,
    shift_defined_name,
    shift_formula,
    shift_index,
    shift_span,
    shift_sqref,
)
from app.domain.value_objects.cell import column_letter, split_ref
from app.infrastructure.excel import csv_io
from app.infrastructure.excel.ooxml import read_workbook
from app.infrastructure.excel.patch_writer import _ATTRS, _SHEETDATA, MAX_PATCH_PART_BYTES, _tag
from app.infrastructure.excel.sheet_reader import RawRow, SheetScanner

_ATTR_VALUE = r"\s*=\s*(\"[^\"]*\"|'[^']*')"
_FORMULA_REF = re.compile(r"[A-Za-z_]")
_QUOTED = re.compile(r"\"[^\"]*\"")
_ENTITIES = (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"))
_PRESENCE_BLOCKERS: tuple[tuple[bytes, str], ...] = (
    (b"drawing", "drawing"),
    (b"legacyDrawing", "comments"),
    (b"tableParts", "table"),
    (b"oleObjects", "objects"),
    (b"controls", "objects"),
    (b"customSheetViews", "custom_views"),
    (b"scenarios", "scenarios"),
    (b"dataConsolidate", "consolidation"),
    (b"smartTags", "smart_tags"),
    (b"cellWatches", "cell_watches"),
    (b"webPublishItems", "web_publish"),
)


def _unescape(text: str) -> str:
    for a, b in _ENTITIES:
        text = text.replace(a, b)
    return text


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _set_attr(open_tag: bytes, name: bytes, value: str | None) -> bytes:
    """Replace (or remove, ``value=None``) one attribute of an opening tag, keeping every other byte."""
    m = re.search(rb"\s" + re.escape(name) + _ATTR_VALUE.encode(), open_tag)
    if m is None:
        if value is None:
            return open_tag
        end = len(open_tag) - (2 if open_tag.endswith(b"/>") else 1)
        return open_tag[:end] + b" " + name + b'="' + value.encode() + b'"' + open_tag[end:]
    if value is None:
        return open_tag[: m.start()] + open_tag[m.end() :]
    quote = m.group(1)[:1]
    return open_tag[: m.start()] + b" " + name + b"=" + quote + value.encode() + quote + open_tag[m.end() :]


def _get_attr(open_tag: bytes, name: bytes) -> str | None:
    m = re.search(rb"\s" + re.escape(name) + _ATTR_VALUE.encode(), open_tag)
    return m.group(1)[1:-1].decode() if m else None


def _formula_has_refs(text: str) -> bool:
    return bool(_FORMULA_REF.search(_QUOTED.sub("", _unescape(text))))


class _SheetRewriter:
    def __init__(self, data: bytes, spec: StructureSpec, report: StructureReport) -> None:
        self.data = data
        self.spec = spec
        self.report = report
        m = _SHEETDATA.search(data)
        if m is None:
            raise CorruptFileError("worksheet has no sheetData", {"part": spec.part})
        self.sd = m
        self.p = m.group(1)
        self.row_open = _tag(self.p, rb"row(?=[\s>/])")
        self.cell_open = _tag(self.p, rb"c(?=[\s>/])")
        self.axis = spec.axis
        self.deleted = spec.deleted

    # ------------------------------------------------------------------ helpers
    def _element(self, local: bytes, text: bytes, start: int = 0) -> Iterator[tuple[int, int, bytes]]:
        """(start, end, open tag) of each ``<local ...>...</local>`` or ``<local .../>``."""
        pattern = re.compile(rb"<" + re.escape(self.p) + local + rb"(?=[\s>/])" + _ATTRS + rb"(/?)>")
        close = b"</" + self.p + local + b">"
        pos = start
        while True:
            m = pattern.search(text, pos)
            if m is None:
                return
            if m.group(1) == b"/":
                end = m.end()
            else:
                c = text.find(close, m.end())
                if c < 0:
                    raise CorruptFileError("unterminated element", {"part": self.spec.part})
                end = c + len(close)
            yield m.start(), end, text[m.start() : m.end()]
            pos = end

    def _shift_ref_attr(self, open_tag: bytes, name: bytes, *, clamp: bool = False) -> tuple[bytes, bool]:
        """Shift a single-area attribute. Returns (tag, deleted). ``clamp``: move instead of delete."""
        value = _get_attr(open_tag, name)
        if not value:
            return open_tag, False
        try:
            moved = shift_area(value, self.axis, self.deleted)
        except ValueError:
            self.report.block("unparsed_reference", attribute=name.decode(), value=value[:60])
            return open_tag, False
        if moved is None:
            if not clamp:
                return open_tag, True
            moved = self._clamp(value)
        return (_set_attr(open_tag, name, moved) if moved != value else open_tag), False

    def _clamp(self, ref: str) -> str:
        """A single position whose row/column is deleted: the next survivor takes its place."""
        first = ref.split(":")[0].replace("$", "")
        try:
            r, c = split_ref(first)
        except ValueError:
            return "A1"
        if self.axis is Axis.ROW:
            r = max(1, r - bisect_left(self.deleted, r))
        else:
            c = max(1, c - bisect_left(self.deleted, c))
        return f"{column_letter(c)}{r}"

    def _rebuild_list(
        self,
        text: bytes,
        container: bytes,
        item: bytes,
        attr: bytes,
        key: str,
        *,
        sqref: bool,
        check_formula: bool = False,
        expected_key: str | None = None,
    ) -> bytes:
        """Shift ``attr`` of every ``item`` inside ``container`` blocks; drop emptied items/blocks."""
        out: list[bytes] = []
        cursor = 0
        expected: list[str] = []
        for c_start, c_end, c_open in list(self._element(container, text)):
            block = text[c_start:c_end]
            if c_open.endswith(b"/>"):
                continue
            inner_start = len(c_open)
            inner_end = len(block) - len(b"</" + self.p + container + b">")
            inner = block[inner_start:inner_end]
            new_inner: list[bytes] = []
            icur = 0
            kept = 0
            for i_start, i_end, i_open in list(self._element(item, inner)):
                body = inner[i_start:i_end]
                value = _get_attr(i_open, attr)
                if value is None:
                    new_inner.append(inner[icur:i_end])
                    icur = i_end
                    kept += 1
                    continue
                try:
                    moved = (
                        shift_sqref(value, self.axis, self.deleted)
                        if sqref
                        else (shift_area(value, self.axis, self.deleted) or "")
                    )
                except ValueError:
                    self.report.block("unparsed_reference", attribute=attr.decode(), value=value[:60])
                    moved = value
                if moved and key == "merge" and ":" in moved and moved.split(":")[0] == moved.split(":")[1]:
                    moved = ""  # a merge of one cell is no merge
                if not moved:
                    new_inner.append(inner[icur:i_start])
                    icur = i_end
                    # drop the whitespace that followed the removed item
                    while icur < len(inner) and inner[icur : icur + 1] in (b" ", b"\n", b"\r", b"\t"):
                        icur += 1
                    self.report.count(f"{key}Removed")
                    continue
                # Only a surviving item keeps formulas to re-anchor (a fully deleted one is dropped,
                # as Excel does, whatever its formula refers to).
                if check_formula:
                    body = self._shift_formulas(body, value, key)
                    if body != inner[i_start:i_end]:
                        self.report.count(f"{key}FormulaShifted")
                kept += 1
                expected.append(moved)
                if moved != value or body != inner[i_start:i_end]:
                    if moved != value:
                        self.report.count(f"{key}Shifted")
                    new_open = _set_attr(i_open, attr, moved)
                    new_inner.append(inner[icur:i_start])
                    new_inner.append(new_open + body[len(i_open) :])
                    icur = i_end
            new_inner.append(inner[icur:])
            out.append(text[cursor:c_start])
            cursor = c_end
            if kept == 0:
                continue  # the whole container goes
            new_open = c_open
            if _get_attr(c_open, b"count") is not None:
                new_open = _set_attr(c_open, b"count", str(kept))
            out.append(new_open + b"".join(new_inner) + block[inner_end:])
        out.append(text[cursor:])
        if expected_key:
            self.report.expected[expected_key] = expected
        return b"".join(out)

    def _shift_formulas(self, body: bytes, sqref: str, key: str) -> bytes:
        """Re-anchor every ``<formula>``/``<formula1|2>`` of ``body``; a blocker when not possible."""

        def one(m: re.Match[bytes]) -> bytes:
            raw = m.group(2).decode("utf-8", "replace")
            if not _formula_has_refs(raw):
                return m.group(0)
            try:
                moved = shift_formula(_unescape(raw), sqref, self.axis, self.deleted)
            except (StructureBlockedError, ValueError) as exc:
                reason = exc.reason if isinstance(exc, StructureBlockedError) else "formula_reference"
                self.report.block(f"{key}_formula", detail=reason)
                return m.group(0)
            if moved == _unescape(raw):
                return m.group(0)
            return m.group(1) + _escape(moved).encode() + m.group(3)

        return re.sub(
            rb"(<(?:\w+:)?formula[12]?(?:\s[^>]*)?>)(.*?)(</(?:\w+:)?formula[12]?>)", one, body, flags=re.S
        )

    # ------------------------------------------------------------------ non-data elements
    def _head(self, head: bytes) -> bytes:
        for start, end, open_tag in list(self._element(b"dimension", head)):
            value = _get_attr(open_tag, b"ref") or ""
            try:
                moved = shift_area(value, self.axis, self.deleted) if value else None
            except ValueError:
                moved = None
            moved = moved or (value.split(":")[0] if value else "A1")
            if moved != value:
                head = head[:start] + _set_attr(open_tag, b"ref", moved) + head[end:]
            self.report.expected["dimension"] = moved
            break
        # selections and the frozen pane's first visible cell: move, never delete
        for local, attrs in ((b"selection", (b"activeCell", b"sqref")), (b"pane", (b"topLeftCell",))):
            out: list[bytes] = []
            cursor = 0
            for start, _end, open_tag in list(self._element(local, head)):
                new_tag = open_tag
                for attr in attrs:
                    current = _get_attr(new_tag, attr)
                    if not current:
                        continue
                    if attr == b"sqref":
                        try:
                            moved = shift_sqref(current, self.axis, self.deleted)
                        except ValueError:
                            moved = ""
                        moved = moved or self._clamp(current)
                        new_tag = _set_attr(new_tag, attr, moved)
                    else:
                        new_tag, _gone = self._shift_ref_attr(new_tag, attr, clamp=True)
                out.append(head[cursor:start])
                out.append(new_tag)
                cursor = start + len(open_tag)
            out.append(head[cursor:])
            head = b"".join(out)
        if self.axis is Axis.COL:
            head = self._cols(head)
        return head

    def _cols(self, head: bytes) -> bytes:
        for c_start, c_end, c_open in list(self._element(b"cols", head)):
            block = head[c_start:c_end]
            inner = block[len(c_open) : len(block) - len(b"</" + self.p + b"cols>")]
            out: list[bytes] = []
            cursor = 0
            kept = 0
            for i_start, i_end, i_open in list(self._element(b"col", inner)):
                lo = int(_get_attr(i_open, b"min") or "0")
                hi = int(_get_attr(i_open, b"max") or "0")
                span = shift_span(lo, hi, self.deleted) if lo and hi else (lo, hi)
                out.append(inner[cursor:i_start])
                cursor = i_end
                if span is None:
                    self.report.count("colsRemoved")
                    continue
                kept += 1
                if span != (lo, hi):
                    self.report.count("colsShifted")
                    new_open = _set_attr(_set_attr(i_open, b"min", str(span[0])), b"max", str(span[1]))
                    out.append(new_open + inner[i_start + len(i_open) : i_end])
                else:
                    out.append(inner[i_start:i_end])
            out.append(inner[cursor:])
            new_block = c_open + b"".join(out) + b"</" + self.p + b"cols>" if kept else b""
            return head[:c_start] + new_block + head[c_end:]
        return head

    def _tail(self, tail: bytes) -> bytes:
        report = self.report
        for local, reason in _PRESENCE_BLOCKERS:
            if re.search(rb"<" + re.escape(self.p) + local + rb"[\s>/]", tail):
                report.block(reason)
        ext_m = re.search(
            rb"<" + re.escape(self.p) + rb"extLst[\s>].*?</" + re.escape(self.p) + rb"extLst>", tail, re.S
        )
        if ext_m and (b"sqref" in ext_m.group(0) or b":f>" in ext_m.group(0) or b"<xm:f" in ext_m.group(0)):
            report.block("extension_ranges")
        # the autofilter
        for start, end, open_tag in list(self._element(b"autoFilter", tail)):
            body = tail[start:end]
            if b"sortState" in body:
                report.block("autofilter_sort")
            if self.axis is Axis.COL and not open_tag.endswith(b"/>") and b"filterColumn" in body:
                report.block("autofilter_columns")
            new_tag, gone = self._shift_ref_attr(open_tag, b"ref")
            if gone:
                report.block("autofilter_deleted")
            else:
                if new_tag != open_tag:
                    report.count("autoFilterShifted")
                tail = tail[:start] + new_tag + tail[start + len(open_tag) :]
                report.expected["autoFilter"] = _get_attr(new_tag, b"ref") or ""
            break
        if re.search(rb"<" + re.escape(self.p) + rb"sortState[\s>/]", tail) and "autofilter_sort" not in [
            b["reason"] for b in report.blockers
        ]:
            report.block("sort_state")
        tail = self._rebuild_list(
            tail, b"mergeCells", b"mergeCell", b"ref", "merge", sqref=False, expected_key="mergeCells"
        )
        tail = self._conditional_formatting(tail)
        tail = self._rebuild_list(
            tail,
            b"dataValidations",
            b"dataValidation",
            b"sqref",
            "validation",
            sqref=True,
            check_formula=True,
            expected_key="dataValidations",
        )
        tail = self._rebuild_list(tail, b"hyperlinks", b"hyperlink", b"ref", "hyperlink", sqref=False)
        tail = self._rebuild_list(
            tail, b"protectedRanges", b"protectedRange", b"sqref", "protected", sqref=True
        )
        tail = self._rebuild_list(tail, b"ignoredErrors", b"ignoredError", b"sqref", "ignored", sqref=True)
        tail = self._breaks(tail, b"rowBreaks" if self.axis is Axis.ROW else b"colBreaks")
        return tail

    def _conditional_formatting(self, tail: bytes) -> bytes:
        out: list[bytes] = []
        cursor = 0
        expected: list[str] = []
        for start, end, open_tag in list(self._element(b"conditionalFormatting", tail)):
            value = _get_attr(open_tag, b"sqref") or ""
            original = tail[start:end]
            try:
                moved = shift_sqref(value, self.axis, self.deleted)
            except ValueError:
                self.report.block("unparsed_reference", attribute="sqref", value=value[:60])
                moved = value
            out.append(tail[cursor:start])
            cursor = end
            if not moved:
                self.report.count("conditionalFormattingRemoved")
                continue
            body = self._shift_formulas(original, value, "conditional_formatting") if value else original
            if body != original:
                self.report.count("conditionalFormattingFormulaShifted")
            expected.append(moved)
            if moved != value:
                self.report.count("conditionalFormattingShifted")
            out.append(
                _set_attr(open_tag, b"sqref", moved) + body[len(open_tag) :] if moved != value else body
            )
        out.append(tail[cursor:])
        self.report.expected["conditionalFormatting"] = expected
        return b"".join(out)

    def _breaks(self, tail: bytes, local: bytes) -> bytes:
        for c_start, c_end, c_open in list(self._element(local, tail)):
            if c_open.endswith(b"/>"):
                return tail
            block = tail[c_start:c_end]
            inner = block[len(c_open) : len(block) - len(b"</" + self.p + local + b">")]
            out: list[bytes] = []
            cursor = 0
            kept = manual = 0
            for i_start, i_end, i_open in list(self._element(b"brk", inner)):
                # ``id`` is zero-based: the break sits before 1-based row/column ``id + 1``, which
                # moves like any position; a deleted one hands the break to the next survivor.
                ident = int(_get_attr(i_open, b"id") or "0")
                target = ident + 1
                moved = target - bisect_left(self.deleted, target) - 1
                out.append(inner[cursor:i_start])
                cursor = i_end
                if moved <= 0:
                    self.report.count("breaksRemoved")
                    continue
                kept += 1
                manual += int((_get_attr(i_open, b"man") or "0") in ("1", "true"))
                out.append(_set_attr(i_open, b"id", str(moved)) if moved != ident else i_open)
            out.append(inner[cursor:])
            if not kept:
                return tail[:c_start] + tail[c_end:]
            new_open = c_open
            if _get_attr(c_open, b"count") is not None:
                new_open = _set_attr(new_open, b"count", str(kept))
            if _get_attr(c_open, b"manualBreakCount") is not None:
                new_open = _set_attr(new_open, b"manualBreakCount", str(manual))
            return tail[:c_start] + new_open + b"".join(out) + b"</" + self.p + local + b">" + tail[c_end:]
        return tail

    # ------------------------------------------------------------------ rows and cells
    def _has_value(self, cell_inner: bytes) -> bool:
        return bool(re.search(rb"<" + re.escape(self.p) + rb"(?:v|is)[\s>]", cell_inner))

    def _cell_r(self, open_tag: bytes, row: int, col: int) -> bytes:
        return _set_attr(open_tag, b"r", f"{column_letter(col)}{row}")

    def _row(self, row_bytes: bytes, r: int, new_r: int) -> bytes | None:
        om = self.row_open.match(row_bytes)
        assert om is not None
        open_tag = row_bytes[: om.end()]
        if om.group(2) == b"/":  # empty <row/>: only the number may move
            return _set_attr(open_tag, b"r", str(new_r)) if new_r != r else row_bytes
        close = b"</" + self.p + b"row>"
        inner = row_bytes[om.end() : len(row_bytes) - len(close)]
        out: list[bytes] = []
        cursor = 0
        pos = 0
        cols: list[int] = []
        while True:
            cm = self.cell_open.search(inner, pos)
            if cm is None:
                break
            if cm.group(2) == b"/":
                end = cm.end()
            else:
                ce = inner.find(b"</" + self.p + b"c>", cm.end())
                if ce < 0:
                    raise CorruptFileError("unterminated cell", {"part": self.spec.part})
                end = ce + len(self.p) + 4
            c_open = inner[cm.start() : cm.end()]
            ref = _get_attr(c_open, b"r")
            if ref is None:
                self.report.block("implicit_refs")
                return row_bytes
            row_no, col = split_ref(ref)
            new_col: int | None = col
            if self.axis is Axis.COL:
                new_col = shift_index(col, self.deleted)
            out.append(inner[cursor : cm.start()])
            cursor = end
            pos = end
            if new_col is None:
                if cm.group(2) != b"/" and self._has_value(inner[cm.end() : end]):
                    self.report.removed_cells += 1
                continue
            cols.append(new_col)
            if row_no != new_r or new_col != col:
                out.append(self._cell_r(c_open, new_r, new_col) + inner[cm.end() : end])
            else:
                out.append(inner[cm.start() : end])
        out.append(inner[cursor:])
        new_open = open_tag
        if new_r != r:
            new_open = _set_attr(new_open, b"r", str(new_r))
        if self.axis is Axis.COL and _get_attr(open_tag, b"spans") is not None:
            new_open = _set_attr(new_open, b"spans", f"{min(cols)}:{max(cols)}" if cols else None)
        return new_open + b"".join(out) + close

    def run(self) -> bytes:
        data = self.data
        sd = self.sd
        if sd.group(3) == b"/":  # no rows at all
            return self._head(data[: sd.start()]) + data[sd.start() : sd.end()] + self._tail(data[sd.end() :])
        sd_close = data.find(b"</" + self.p + b"sheetData>", sd.end())
        if sd_close < 0:
            raise CorruptFileError("unterminated sheetData", {"part": self.spec.part})
        body = data[sd.end() : sd_close]
        if re.search(rb"<" + re.escape(self.p) + rb"f[\s>/]", body):
            self.report.block("formulas")
        out: list[bytes] = []
        cursor = 0
        pos = 0
        close = b"</" + self.p + b"row>"
        while True:
            rm = self.row_open.search(body, pos)
            if rm is None:
                break
            r_val = _get_attr(body[rm.start() : rm.end()], b"r")
            if r_val is None or not r_val.isdigit():
                self.report.block("implicit_refs")
                break
            r = int(r_val)
            if rm.group(2) == b"/":
                end = rm.end()
            else:
                ci = body.find(close, rm.end())
                if ci < 0:
                    raise CorruptFileError("unterminated row", {"part": self.spec.part})
                end = ci + len(close)
            pos = end
            if self.axis is Axis.ROW:
                new_r = shift_index(r, self.deleted)
                if new_r is None:
                    row_body = body[rm.start() : end]
                    self.report.removed_cells += len(
                        re.findall(
                            rb"<" + re.escape(self.p) + rb"v[\s>]|<" + re.escape(self.p) + rb"is[\s>]",
                            row_body,
                        )
                    )
                    out.append(body[cursor : rm.start()])
                    cursor = end
                    self.report.count("rowsRemoved")
                    continue
                if new_r == r:
                    continue
                new_row = self._row(body[rm.start() : end], r, new_r)
            else:
                new_row = self._row(body[rm.start() : end], r, r)
            out.append(body[cursor : rm.start()])
            out.append(new_row if new_row is not None else body[rm.start() : end])
            cursor = end
        out.append(body[cursor:])
        head = self._head(data[: sd.start()])
        tail = self._tail(data[sd_close:])
        return head + data[sd.start() : sd.end()] + b"".join(out) + tail


# ---------------------------------------------------------------------------------- workbook level
def _rewrite_defined_names(wb: bytes, spec: StructureSpec, report: StructureReport) -> bytes | None:
    pattern = re.compile(
        rb"(<(?:[A-Za-z_][\w.\-]*:)?definedName\b[^>]*>)(.*?)(</(?:[A-Za-z_][\w.\-]*:)?definedName>)", re.S
    )
    out: list[bytes] = []
    cursor = 0
    changed = False
    for m in pattern.finditer(wb):
        text = _unescape(m.group(2).decode("utf-8"))
        try:
            moved = shift_defined_name(text, spec.sheet_name, spec.axis, spec.deleted)
        except StructureBlockedError as exc:
            report.block(exc.reason, name=_get_attr(m.group(1), b"name") or "")
            continue
        if moved is None:
            continue
        changed = True
        report.count("definedNamesShifted")
        out.append(wb[cursor : m.start(2)])
        out.append(_escape(moved).encode())
        cursor = m.end(2)
    if not changed:
        return None
    out.append(wb[cursor:])
    return b"".join(out)


def _mentions(data: bytes, sheet: str) -> bool:
    names = {sheet, sheet.replace("'", "''")}
    for name in names:
        for probe in (f"'{name}'!", f"{name}!", f'sheet="{name}"', f"&apos;{name}&apos;!"):
            if probe.encode() in data:
                return True
    return False


def _scan_references(zin: zipfile.ZipFile, spec: StructureSpec, report: StructureReport) -> None:
    """Other parts that address the sheet by name would point at the wrong cells afterwards."""
    for info in zin.infolist():
        name = info.filename
        if name == spec.part or name == spec.main_part or not name.endswith(".xml"):
            continue
        if info.file_size > 64 * 1024 * 1024:
            continue
        folder = name.split("/")[1] if name.startswith("xl/") and name.count("/") >= 2 else ""
        if folder not in (
            "charts",
            "pivotCache",
            "pivotTables",
            "worksheets",
            "chartsheets",
            "externalLinks",
            "tables",
        ):
            continue
        if _mentions(zin.read(name), spec.sheet_name):
            report.block("referenced_elsewhere", part=name)


def _write_package(src: Path, dst: Path, replaced: dict[str, bytes]) -> None:
    with (
        zipfile.ZipFile(src) as zin,
        dst.open("xb") as raw,
        zipfile.ZipFile(raw, "w", allowZip64=True) as zout,
    ):
        for info in zin.infolist():
            clone = copy.copy(info)
            content = replaced.get(info.filename)
            if content is not None:
                clone.file_size = len(content)
                with zout.open(clone, "w", force_zip64=len(content) > 2**31) as fdst:
                    fdst.write(content)
            else:
                with (
                    zin.open(info) as fsrc,
                    zout.open(clone, "w", force_zip64=info.file_size > 2**31) as fdst,
                ):
                    shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
        zout.close()
        raw.flush()
        os.fsync(raw.fileno())


def _ooxml(src: Path, spec: StructureSpec) -> tuple[StructureReport, dict[str, bytes]]:
    report = StructureReport()
    replaced: dict[str, bytes] = {}
    if not spec.part or not spec.main_part:
        report.block("sheet_not_editable")
        return report, replaced
    with zipfile.ZipFile(src) as zin:
        infos = {i.filename: i for i in zin.infolist()}
        info = infos.get(spec.part)
        if info is None:
            raise CorruptFileError("worksheet part missing", {"part": spec.part})
        if info.file_size > MAX_PATCH_PART_BYTES:
            report.block("part_too_large")
            return report, replaced
        data = zin.read(spec.part)
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            report.block("utf16_part")
            return report, replaced
        new = _SheetRewriter(data, spec, report).run()
        if new != data:
            replaced[spec.part] = new
            report.changed_parts.append(spec.part)
        wb = _rewrite_defined_names(zin.read(spec.main_part), spec, report)
        if wb is not None:
            replaced[spec.main_part] = wb
            report.changed_parts.append(spec.main_part)
        _scan_references(zin, spec, report)
    return report, replaced


def _csv(src: Path, spec: StructureSpec) -> tuple[StructureReport, bytes, str]:
    report = StructureReport()
    if spec.csv_dialect is None:
        report.block("csv_dialect_unknown")
        return report, b"", ""
    dialect = csv_io.CsvDialect.from_json(spec.csv_dialect)
    if not dialect.roundtrip:
        report.block("csv_not_roundtrip")
        return report, b"", ""
    raw = src.read_bytes()
    bom = bytes.fromhex(dialect.bom)
    text = raw[len(bom) :].decode(dialect.encoding)
    records = list(csv_io.parse(text, dialect.delimiter, dialect.quotechar))
    deleted = set(spec.deleted)
    out: list[str] = []
    if spec.axis is Axis.ROW:
        cursor = 0
        for i, rec in enumerate(records):
            if rec.index not in deleted:
                continue
            nxt = records[i + 1].start if i + 1 < len(records) else len(text)
            if i + 1 == len(records) and i > 0 and nxt == rec.end and not dialect.trailing_newline:
                # the last record without a terminator: drop the terminator before it instead
                out.append(text[cursor : records[i - 1].end])
            else:
                out.append(text[cursor : rec.start])
            cursor = nxt
            report.count("rowsRemoved")
            report.removed_cells += sum(1 for f in rec.fields if f)
        out.append(text[cursor:])
    else:
        cursor = 0
        for rec in records:
            if len(rec.fields) < spec.deleted[0]:
                continue
            keep = [
                (v, q)
                for c, (v, q) in enumerate(zip(rec.fields, rec.quoted, strict=True), 1)
                if c not in deleted
            ]
            report.removed_cells += sum(1 for c, v in enumerate(rec.fields, 1) if c in deleted and v)
            line = dialect.delimiter.join(
                csv_io._encode_field(v, q, dialect.delimiter, dialect.quotechar) for v, q in keep
            )
            out.append(text[cursor : rec.start])
            out.append(line)
            cursor = rec.end
        out.append(text[cursor:])
    new_text = "".join(out)
    data = bom + new_text.encode(dialect.encoding)
    return report, data, new_text


# ------------------------------------------------------------------------------------- public API
def plan_structure(src: Path, fmt: str, spec: StructureSpec) -> StructureReport:
    """Dry run: what the deletion would change and what blocks it. Nothing is written."""
    if fmt == "csv":
        return _csv(src, spec)[0]
    return _ooxml(src, spec)[0]


def write_structure(
    src: Path, dst: Path, fmt: str, spec: StructureSpec, on_written: Callable[[], None] | None = None
) -> tuple[StructureReport, dict[str, Any]]:
    """Write the new version to ``dst`` (must not exist), verify it, return (report, verification)."""
    if fmt == "csv":
        report, data, _text = _csv(src, spec)
        if report.blockers:
            raise PreservationRiskBlockedError(
                "deletion cannot be done safely", {"blockers": report.blockers}
            )
        with dst.open("xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if on_written is not None:
            on_written()
        return report, verify_csv_structure(src, dst, spec)
    report, replaced = _ooxml(src, spec)
    if report.blockers:
        raise PreservationRiskBlockedError("deletion cannot be done safely", {"blockers": report.blockers})
    _write_package(src, dst, replaced)
    if on_written is not None:
        on_written()
    return report, verify_ooxml_structure(src, dst, spec, report)


# ------------------------------------------------------------------------------------ verification
def _fail(check: str, **params: object) -> VerificationFailedError:
    return VerificationFailedError("post-write verification failed", {"check": check, **params})


def _sha(zf: zipfile.ZipFile, name: str) -> str:
    h = hashlib.sha256()
    with zf.open(name) as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _cell_sig(c: Any) -> tuple[Any, ...]:
    return (c.t, c.s, c.v, c.inline, c.f_text)


def verify_ooxml_structure(
    src: Path, dst: Path, spec: StructureSpec, report: StructureReport
) -> dict[str, Any]:
    """Independent of the writer: package, every surviving cell at its new place, references."""
    assert spec.part is not None
    with zipfile.ZipFile(src) as za, zipfile.ZipFile(dst) as zb:
        names_a = [i.filename for i in za.infolist()]
        names_b = [i.filename for i in zb.infolist()]
        if names_a != names_b:
            raise _fail("package_parts")
        allowed = set(report.changed_parts)
        for name in names_a:
            if name not in allowed and _sha(za, name) != _sha(zb, name):
                raise _fail("untouched_part", part=name)
        old = SheetScanner(za, spec.part)
        new = SheetScanner(zb, spec.part)
        rows_checked = cells_checked = 0
        for exp, got in itertools.zip_longest(_expected_rows(old.rows(), spec), new.rows()):
            if exp is None or got is None:
                raise _fail("row_count")
            er, ecells, eprops = exp
            if got.r != er:
                raise _fail("row_number", expected=er, actual=got.r)
            if got.props_key != eprops:
                raise _fail("row_properties", row=got.r)
            gcells = [(c.col, _cell_sig(c)) for c in got.cells]
            if gcells != ecells:
                raise _fail("cell_values", row=got.r)
            rows_checked += 1
            cells_checked += len(gcells)
        if rows_checked != new.summary.row_count:
            raise _fail("row_count", expected=rows_checked, actual=new.summary.row_count)
        feats = new.summary.features
        for key in ("mergeCells", "conditionalFormatting", "dataValidations"):
            if key in report.expected and list(feats.get(key, [])) != list(report.expected[key]):
                raise _fail(f"{key}_shifted")
        if "autoFilter" in report.expected and feats.get("autoFilter", "") != report.expected["autoFilter"]:
            raise _fail("autoFilter_shifted")
        main = spec.main_part or ""
        info = read_workbook(zb, main, set(names_b))
        sheet_names = [s.name for s in info.sheets]
    with dst.open("rb") as fh:
        try:
            wb = openpyxl.load_workbook(fh, read_only=True, data_only=False, keep_links=True)
        except Exception as exc:
            raise _fail("independent_reopen", error=type(exc).__name__) from exc
        try:
            if wb.sheetnames != sheet_names:
                raise _fail("independent_reopen_sheets")
        finally:
            wb.close()
    return {
        "passed": True,
        "checks": [
            "package_parts",
            "untouched_parts",
            "row_numbers",
            "row_properties",
            "cell_values",
            "references_shifted",
            "independent_reopen",
        ],
        "axis": spec.axis.value,
        "deleted": list(spec.deleted),
        "rowsVerified": rows_checked,
        "cellsVerified": cells_checked,
        "adjustments": dict(report.adjustments),
    }


def _expected_rows(
    rows: Iterator[RawRow], spec: StructureSpec
) -> Iterator[tuple[int, list[tuple[int, tuple[Any, ...]]], bytes]]:
    for row in rows:
        if spec.axis is Axis.ROW:
            new_r = shift_index(row.r, spec.deleted)
            if new_r is None:
                continue
            props = row.props_key.replace(repr(("r", str(row.r))).encode(), repr(("r", str(new_r))).encode())
            yield new_r, [(c.col, _cell_sig(c)) for c in row.cells], props
        else:
            cells = []
            for c in row.cells:
                nc = shift_index(c.col, spec.deleted)
                if nc is not None:
                    cells.append((nc, _cell_sig(c)))
            yield row.r, cells, row.props_key


def verify_csv_structure(src: Path, dst: Path, spec: StructureSpec) -> dict[str, Any]:
    assert spec.csv_dialect is not None
    dialect = csv_io.CsvDialect.from_json(spec.csv_dialect)
    bom = bytes.fromhex(dialect.bom)
    a_raw, b_raw = src.read_bytes(), dst.read_bytes()
    if not b_raw.startswith(bom):
        raise _fail("bom")
    a = a_raw[len(bom) :].decode(dialect.encoding)
    b = b_raw[len(bom) :].decode(dialect.encoding)
    ra = list(csv_io.parse(a, dialect.delimiter, dialect.quotechar))
    rb = list(csv_io.parse(b, dialect.delimiter, dialect.quotechar))
    deleted = set(spec.deleted)
    if spec.axis is Axis.ROW:
        survivors = [r for r in ra if r.index not in deleted]
        if len(survivors) != len(rb):
            raise _fail("record_count", expected=len(survivors), actual=len(rb))
        for x, y in zip(survivors, rb, strict=True):
            if a[x.start : x.end] != b[y.start : y.end]:
                raise _fail("record_bytes", record=y.index)
    else:
        if len(ra) != len(rb):
            raise _fail("record_count", expected=len(ra), actual=len(rb))
        for x, y in zip(ra, rb, strict=True):
            exp = (
                [v for c, v in enumerate(x.fields, 1) if c not in deleted]
                if len(x.fields) >= spec.deleted[0]
                else x.fields
            )
            if y.fields != exp:
                raise _fail("record_fields", record=y.index)
    return {
        "passed": True,
        "checks": ["bom", "record_count", "record_bytes" if spec.axis is Axis.ROW else "record_fields"],
        "axis": spec.axis.value,
        "deleted": list(spec.deleted),
        "recordsVerified": len(rb),
    }
