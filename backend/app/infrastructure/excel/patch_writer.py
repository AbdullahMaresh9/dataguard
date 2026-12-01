"""SurgicalPatchWriter — writes new values into existing cell positions (EXCEL_PRESERVATION.md §7.1).

Byte-splicing instead of re-serialising: the worksheet part is scanned with quote-aware tag
patterns, only the ``<row>`` elements that contain target cells are rebuilt, and every other byte
of the part (namespace declarations, ``mc:Ignorable``, element order, unknown attributes, other
rows) is copied verbatim. Other parts are copied unchanged in their original order with their
original ``ZipInfo``; ``workbook.xml`` is touched only to set ``calcPr@fullCalcOnLoad="1"``.

Never used: openpyxl/xlsxwriter to save (ADR-007).
"""

from __future__ import annotations

import copy
import os
import re
import shutil
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.domain.errors import CorruptFileError, PreservationRiskBlockedError
from app.domain.rules.excel_dates import iso_to_serial
from app.domain.value_objects.cell import CellValue, cell_ref, split_ref
from app.infrastructure.excel.ooxml import read_workbook, string_item_text
from app.infrastructure.excel.xmlsafe import iterparse, local

_NAME = rb"(?:[A-Za-z_][\w.\-]*:)?"
_ATTRS = rb"(?:\s+[^\s=/>]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*\s*"
_ATTR = re.compile(rb"([^\s=/>]+)\s*=\s*(\"[^\"]*\"|'[^']*')")
_SHEETDATA = re.compile(rb"<(" + _NAME + rb")sheetData(" + _ATTRS + rb")(/?)>")
_NUMBER = re.compile(r"^-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")
_LITERAL_ESC = re.compile(r"_x[0-9A-Fa-f]{4}_")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_FULLCALC = re.compile(rb"\sfullCalcOnLoad\s*=\s*(\"[^\"]*\"|'[^']*')")
MAX_PATCH_PART_BYTES = 768 * 1024 * 1024
EXCEL_ERRORS = frozenset(
    ("#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA", "#SPILL!", "#CALC!")
)


@dataclass(frozen=True, slots=True)
class CellPatch:
    row: int
    col: int
    value: CellValue


@dataclass(frozen=True, slots=True)
class SheetPatchSpec:
    part: str
    cells: Sequence[CellPatch]
    col_styles: dict[int, int] = field(default_factory=dict)  # <col style> defaults for new cells


@dataclass(slots=True)
class CellWriteInfo:
    part: str
    row: int
    col: int
    old_style: int | None
    old_had_formula: bool
    inserted: bool


@dataclass(slots=True)
class WriteReport:
    changed_parts: list[str] = field(default_factory=list)
    removed_parts: list[str] = field(default_factory=list)
    cells: list[CellWriteInfo] = field(default_factory=list)
    formula_delta: dict[str, int] = field(default_factory=dict)
    full_calc_set: bool = False


def _blocked(reason: str, **params: object) -> PreservationRiskBlockedError:
    return PreservationRiskBlockedError("cell cannot be written safely", {"reason": reason, **params})


def _tag(prefix: bytes, local: bytes) -> re.Pattern[bytes]:
    return re.compile(rb"<" + re.escape(prefix) + local + rb"(" + _ATTRS + rb")(/?)>")


def _attrs(blob: bytes) -> list[tuple[bytes, bytes]]:
    return [(m.group(1), m.group(2)) for m in _ATTR.finditer(blob)]


def _attr_value(attrs: list[tuple[bytes, bytes]], name: bytes) -> str | None:
    for k, v in attrs:
        if k == name:
            return v[1:-1].decode()
    return None


def escape_text(value: str) -> str:
    value = _LITERAL_ESC.sub(lambda m: "_x005F" + m.group(0), value)
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    value = _CONTROL.sub(lambda m: f"_x{ord(m.group(0)):04X}_", value)
    return value.replace("\r", "&#13;")


def _escape_formula(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")


class _SheetPatcher:
    def __init__(
        self,
        data: bytes,
        spec: SheetPatchSpec,
        date1904: bool,
        report: WriteReport,
        shared: dict[str, int] | None = None,
    ) -> None:
        self.data = data
        self.spec = spec
        self.date1904 = date1904
        self.report = report
        # text → index of an existing plain <si>: such a value is written as a reference to it, so
        # restoring a value read from the shared table (undo after save) restores the original bytes.
        self.shared = shared or {}
        m = _SHEETDATA.search(data)
        if m is None:
            raise CorruptFileError("worksheet has no sheetData", {"part": spec.part})
        self.sd = m
        self.p = m.group(1)
        self.row_open = _tag(self.p, rb"row(?=[\s>/])")
        self.cell_open = _tag(self.p, rb"c(?=[\s>/])")
        self.f_open = _tag(self.p, rb"f(?=[\s>/])")
        self.formula_delta = 0

    # ------------------------------------------------------------------ cells
    def _build_cell(
        self, row: int, col: int, attrs: list[tuple[bytes, bytes]] | None, value: CellValue
    ) -> bytes:
        p = self.p.decode()
        if attrs is None:
            attrs = [(b"r", f'"{cell_ref(row, col)}"'.encode())]
            style = self.spec.col_styles.get(col)
            if style:
                attrs.append((b"s", f'"{style}"'.encode()))
        kept = [(k, v) for k, v in attrs if k not in (b"t",)]
        t: str | None = None
        body = ""
        if value.t == "z" and not any(k == b"s" for k, _v in kept):
            # An empty cell without a style is the same as no cell: leave no element behind.
            return b""
        if value.t == "s" and value.raw in self.shared:
            t = "s"
            body = f"<{p}v>{self.shared[value.raw]}</{p}v>"
        elif value.t == "s":
            t = "inlineStr"
            text = escape_text(value.raw)
            space = ' xml:space="preserve"' if value.raw != value.raw.strip() or "\n" in value.raw else ""
            body = f"<{p}is><{p}t{space}>{text}</{p}t></{p}is>"
        elif value.t == "n":
            if not _NUMBER.match(value.raw):
                raise _blocked("invalid_number")
            body = f"<{p}v>{value.raw}</{p}v>"
        elif value.t == "b":
            if value.raw not in ("0", "1"):
                raise _blocked("invalid_boolean")
            t = "b"
            body = f"<{p}v>{value.raw}</{p}v>"
        elif value.t == "d":
            if value.serial and _NUMBER.match(value.serial):
                serial = value.serial  # exact serial read from the file (keeps the original bytes)
            else:
                try:
                    serial = iso_to_serial(value.raw, self.date1904)
                except ValueError as exc:
                    raise _blocked("invalid_date") from exc
            body = f"<{p}v>{serial}</{p}v>"
        elif value.t == "e":
            if value.raw not in EXCEL_ERRORS:
                raise _blocked("invalid_error_value")
            t = "e"
            body = f"<{p}v>{escape_text(value.raw)}</{p}v>"
        elif value.t == "f":
            formula = (value.formula or "").removeprefix("=")
            if not formula:
                raise _blocked("empty_formula")
            body = f"<{p}f>{_escape_formula(formula)}</{p}f>"
        elif value.t != "z":
            raise _blocked("unsupported_type", type=value.t)
        if t is not None:
            kept.append((b"t", f'"{t}"'.encode()))
        head = b"<" + self.p + b"c" + b"".join(b" " + k + b"=" + v for k, v in kept)
        if not body:
            return head + b"/>"
        return head + b">" + body.encode() + b"</" + self.p + b"c>"

    def _patch_existing(self, cell_bytes: bytes, attrs: list[tuple[bytes, bytes]], patch: CellPatch) -> bytes:
        if _attr_value(attrs, b"vm") is not None or _attr_value(attrs, b"cm") is not None:
            raise _blocked("cell_metadata", ref=cell_ref(patch.row, patch.col))
        fm = self.f_open.search(cell_bytes)
        had_formula = fm is not None
        if fm is not None:
            fattrs = _attrs(fm.group(1))
            kind = _attr_value(fattrs, b"t")
            if kind in ("array", "dataTable"):
                raise _blocked("array_formula", ref=cell_ref(patch.row, patch.col))
            if kind == "shared" and _attr_value(fattrs, b"ref") is not None:
                raise _blocked("shared_formula_master", ref=cell_ref(patch.row, patch.col))
        s = _attr_value(attrs, b"s")
        self.report.cells.append(
            CellWriteInfo(
                self.spec.part,
                patch.row,
                patch.col,
                int(s) if s and s.isdigit() else None,
                had_formula,
                False,
            )
        )
        self.formula_delta += (patch.value.t == "f") - had_formula
        return self._build_cell(patch.row, patch.col, attrs, patch.value)

    def _new_cell(self, patch: CellPatch) -> bytes:
        style = self.spec.col_styles.get(patch.col)
        self.report.cells.append(
            CellWriteInfo(self.spec.part, patch.row, patch.col, style or None, False, True)
        )
        self.formula_delta += patch.value.t == "f"
        return self._build_cell(patch.row, patch.col, None, patch.value)

    # ------------------------------------------------------------------ rows
    def _patch_row(self, row_bytes: bytes, r: int, patches: list[CellPatch]) -> bytes:
        om = self.row_open.match(row_bytes)
        if om is None:  # pragma: no cover - matched by the caller
            raise CorruptFileError("malformed row", {"part": self.spec.part})
        close = b"</" + self.p + b"row>"
        self_closing = om.group(2) == b"/"
        open_tag = row_bytes[: om.end()] if not self_closing else row_bytes[: om.end() - 2] + b">"
        inner = b"" if self_closing else row_bytes[om.end() : len(row_bytes) - len(close)]
        out: list[bytes] = []
        cursor = 0
        last_cell_end = 0
        pending = sorted(patches, key=lambda c: c.col)
        min_col = max_col = None
        pos = 0
        while True:
            cm = self.cell_open.search(inner, pos)
            if cm is None:
                break
            if cm.group(2) == b"/":
                end = cm.end()
            else:
                close_c = inner.find(b"</" + self.p + b"c>", cm.end())
                if close_c < 0:
                    raise CorruptFileError("unterminated cell", {"part": self.spec.part})
                end = close_c + len(self.p) + 4
            attrs = _attrs(cm.group(1))
            ref = _attr_value(attrs, b"r")
            if ref is None:
                raise _blocked("implicit_refs")
            row_no, col = split_ref(ref)
            if row_no != r:
                raise CorruptFileError("cell outside its row", {"part": self.spec.part})
            while pending and pending[0].col < col:
                out.append(inner[cursor : cm.start()])
                cursor = cm.start()
                out.append(self._new_cell(pending.pop(0)))
            if pending and pending[0].col == col:
                out.append(inner[cursor : cm.start()])
                out.append(self._patch_existing(inner[cm.start() : end], attrs, pending.pop(0)))
                cursor = end
            last_cell_end = end
            pos = end
            if not pending:
                break
        inserted_cols = [c.col for c in pending if c.value.t != "z"]
        if pending:
            out.append(inner[cursor:last_cell_end])
            cursor = last_cell_end
            out.extend(self._new_cell(c) for c in pending)
        out.append(inner[cursor:])
        if inserted_cols:
            min_col, max_col = min(inserted_cols), max(inserted_cols)
            open_tag = self._widen_spans(open_tag, min_col, max_col)
        return open_tag + b"".join(out) + close

    def _widen_spans(self, open_tag: bytes, lo: int, hi: int) -> bytes:
        m = re.search(rb"\sspans\s*=\s*\"(\d+):(\d+)\"", open_tag)
        if m is None:
            return open_tag
        a, b = int(m.group(1)), int(m.group(2))
        if lo >= a and hi <= b:
            return open_tag
        return open_tag[: m.start()] + f' spans="{min(a, lo)}:{max(b, hi)}"'.encode() + open_tag[m.end() :]

    def _new_row(self, r: int, patches: list[CellPatch]) -> bytes:
        cells = b"".join(self._new_cell(c) for c in sorted(patches, key=lambda c: c.col))
        if not cells:  # only clears of cells that do not exist: no row element either
            return b""
        return b"<" + self.p + f'row r="{r}">'.encode() + cells + b"</" + self.p + b"row>"

    def run(self) -> list[bytes | memoryview]:
        """The patched part as a list of chunks; untouched stretches are zero-copy views of the input."""
        by_row: dict[int, list[CellPatch]] = {}
        for c in self.spec.cells:
            by_row.setdefault(c.row, []).append(c)
        pending_rows = sorted(by_row)
        sd = self.sd
        data = memoryview(self.data)
        out: list[bytes | memoryview] = []
        if sd.group(3) == b"/":  # <sheetData/> — no rows at all
            rows = b"".join(self._new_row(r, by_row[r]) for r in pending_rows)
            open_tag = bytes(data[sd.start() : sd.end() - 2]) + b">"
            return [data[: sd.start()], open_tag, rows, b"</" + self.p + b"sheetData>", data[sd.end() :]]
        raw = self.data
        sd_close = raw.find(b"</" + self.p + b"sheetData>", sd.end())
        if sd_close < 0:
            raise CorruptFileError("unterminated sheetData", {"part": self.spec.part})
        cursor = 0
        pos = sd.end()
        close = b"</" + self.p + b"row>"
        while pending_rows:
            rm = self.row_open.search(raw, pos, sd_close)
            if rm is None:
                break
            r_val = _attr_value(_attrs(rm.group(1)), b"r")
            if r_val is None or not r_val.isdigit():
                raise _blocked("implicit_refs")
            r = int(r_val)
            while pending_rows and pending_rows[0] < r:
                nr = pending_rows.pop(0)
                out.append(data[cursor : rm.start()])
                cursor = rm.start()
                out.append(self._new_row(nr, by_row[nr]))
            if pending_rows and pending_rows[0] == r:
                pending_rows.pop(0)
                if rm.group(2) == b"/":
                    end = rm.end()
                else:
                    c_idx = raw.find(close, rm.end(), sd_close + 1)
                    if c_idx < 0:
                        raise CorruptFileError("unterminated row", {"part": self.spec.part})
                    end = c_idx + len(close)
                out.append(data[cursor : rm.start()])
                out.append(self._patch_row(raw[rm.start() : end], r, by_row[r]))
                cursor = end
                pos = end
            else:
                pos = rm.end()
        if pending_rows:
            out.append(data[cursor:sd_close])
            cursor = sd_close
            out.extend(self._new_row(r, by_row[r]) for r in pending_rows)
        out.append(data[cursor:])
        return out


# ---------------------------------------------------------------------------- workbook-level edits
_WB_AFTER = (b"definedNames", b"externalReferences", b"functionGroups", b"sheets")


def set_full_calc_on_load(workbook_xml: bytes) -> bytes | None:
    """calcPr@fullCalcOnLoad="1"; None when it is already set (part left untouched)."""
    m = re.search(rb"<(" + _NAME + rb")calcPr(" + _ATTRS + rb")(/?)>", workbook_xml)
    if m is not None:
        attrs = m.group(2)
        fm = _FULLCALC.search(attrs)
        if fm is not None and fm.group(1)[1:-1] in (b"1", b"true"):
            return None
        new_attrs = attrs[: fm.start()] + attrs[fm.end() :] if fm else attrs
        new_attrs = new_attrs.rstrip() + b' fullCalcOnLoad="1"'
        tag = b"<" + m.group(1) + b"calcPr" + new_attrs + (b"/>" if m.group(3) else b">")
        return workbook_xml[: m.start()] + tag + workbook_xml[m.end() :]
    root = re.search(rb"<(" + _NAME + rb")workbook[\s>]", workbook_xml)
    prefix = root.group(1) if root else b""
    for name in _WB_AFTER:
        close = re.search(rb"</" + re.escape(prefix) + name + rb">", workbook_xml)
        empty = re.search(rb"<" + re.escape(prefix) + name + _ATTRS + rb"/>", workbook_xml)
        hit = close or empty
        if hit is not None:
            at = hit.end()
            return workbook_xml[:at] + b"<" + prefix + b'calcPr fullCalcOnLoad="1"/>' + workbook_xml[at:]
    raise CorruptFileError("workbook without sheets element", {"part": "workbook"})


def _remove_tag(xml: bytes, local: bytes, attr: bytes, value: str) -> bytes:
    pattern = re.compile(rb"<" + _NAME + local + rb"(" + _ATTRS + rb")/>\s*")
    for m in pattern.finditer(xml):
        if _attr_value(_attrs(m.group(1)), attr) == value:
            return xml[: m.start()] + xml[m.end() :]
    return xml


# ---------------------------------------------------------------------------------------- writer
@dataclass(frozen=True, slots=True)
class WorkbookContext:
    main_part: str
    date1904: bool
    has_formulas: bool
    calc_chain_part: str | None


def _same_bytes(chunks: list[bytes | memoryview], data: bytes) -> bool:
    if sum(len(c) for c in chunks) != len(data):
        return False
    pos = 0
    view = memoryview(data)
    for chunk in chunks:
        n = len(chunk)
        if view[pos : pos + n] != chunk:
            return False
        pos += n
    return True


def _shared_indices(zin: zipfile.ZipFile, main_part: str, names: set[str], texts: set[str]) -> dict[str, int]:
    """Index of the first plain (not rich) shared string equal to each wanted text."""
    part = read_workbook(zin, main_part, names).shared_strings_part
    if part is None or part not in names:
        return {}
    found: dict[str, int] = {}
    index = 0
    with zin.open(part) as fh:
        for _ev, el in iterparse(fh, part, events=("end",)):
            if local(el.tag) != "si":
                continue
            text, rich = string_item_text(el)
            if not rich and text in texts and text not in found:
                found[text] = index
            index += 1
            el.clear()
            while el.getprevious() is not None:
                del el.getparent()[0]
    return found


def write_patched(src: Path, dst: Path, ctx: WorkbookContext, specs: Sequence[SheetPatchSpec]) -> WriteReport:
    """Write a patched copy of ``src`` to the new file ``dst`` (must not exist) and fsync it."""
    report = WriteReport()
    replaced: dict[str, bytes | list[bytes | memoryview]] = {}
    with zipfile.ZipFile(src) as zin:
        infos = {i.filename: i for i in zin.infolist()}
        texts = {c.value.raw for spec in specs for c in spec.cells if c.value.t == "s"}
        shared = _shared_indices(zin, ctx.main_part, set(infos), texts) if texts else {}
        for spec in specs:
            info = infos.get(spec.part)
            if info is None:
                raise CorruptFileError("worksheet part missing", {"part": spec.part})
            if info.file_size > MAX_PATCH_PART_BYTES:
                raise _blocked("part_too_large", part=spec.part)
            data = zin.read(spec.part)
            if data.startswith((b"\xff\xfe", b"\xfe\xff")):
                raise _blocked("utf16_part", part=spec.part)
            patcher = _SheetPatcher(data, spec, ctx.date1904, report, shared)
            new = patcher.run()
            report.formula_delta[spec.part] = patcher.formula_delta
            if not _same_bytes(new, data):
                replaced[spec.part] = new
                report.changed_parts.append(spec.part)
        formula_removed = any(c.old_had_formula for c in report.cells)
        if replaced and (ctx.has_formulas or any(v.value.t == "f" for s in specs for v in s.cells)):
            wb = set_full_calc_on_load(zin.read(ctx.main_part))
            if wb is not None:
                replaced[ctx.main_part] = wb
                report.changed_parts.append(ctx.main_part)
                report.full_calc_set = True
        removed: set[str] = set()
        if formula_removed and ctx.calc_chain_part and ctx.calc_chain_part in infos:
            # calcChain lists formula cells; a stale entry makes Excel offer a repair (§4 matrix).
            removed.add(ctx.calc_chain_part)
            ct = _remove_tag(
                zin.read("[Content_Types].xml"), b"Override", b"PartName", "/" + ctx.calc_chain_part
            )
            replaced["[Content_Types].xml"] = ct
            folder, name = ctx.main_part.rsplit("/", 1) if "/" in ctx.main_part else ("", ctx.main_part)
            rels_name = f"{folder}/_rels/{name}.rels" if folder else f"_rels/{name}.rels"
            target = ctx.calc_chain_part[len(folder) + 1 :] if folder else ctx.calc_chain_part
            rels = zin.read(rels_name)
            new_rels = _remove_tag(rels, b"Relationship", b"Target", target)
            if new_rels == rels:
                new_rels = _remove_tag(rels, b"Relationship", b"Target", "/" + ctx.calc_chain_part)
            replaced[rels_name] = new_rels
            report.changed_parts += ["[Content_Types].xml", rels_name]
            report.removed_parts.append(ctx.calc_chain_part)
        with dst.open("xb") as raw, zipfile.ZipFile(raw, "w", allowZip64=True) as zout:
            for info in zin.infolist():
                if info.filename in removed:
                    continue
                clone = copy.copy(info)
                content = replaced.get(info.filename)
                if content is not None:
                    chunks = [content] if isinstance(content, bytes) else content
                    size = sum(len(c) for c in chunks)
                    clone.file_size = size
                    with zout.open(clone, "w", force_zip64=size > 2**31) as fdst:
                        for chunk in chunks:
                            fdst.write(chunk)
                else:
                    with (
                        zin.open(info) as fsrc,
                        zout.open(clone, "w", force_zip64=info.file_size > 2**31) as fdst,
                    ):
                        shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
            zout.close()
            raw.flush()
            os.fsync(raw.fileno())
    return report
