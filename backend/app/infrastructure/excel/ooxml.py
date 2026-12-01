"""Workbook-level OOXML structure: relationships, workbook.xml, styles and shared strings.

All parsing is read-only and uses the hardened parser (``xmlsafe``). Cell text is never logged.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any

from app.infrastructure.excel.container import check_part_name
from app.infrastructure.excel.xmlsafe import iterparse, local, parse_bytes

REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
R_ID = f"{{{REL_NS}}}id"
REL_TYPES = {
    "worksheet": "/worksheet",
    "chartsheet": "/chartsheet",
    "dialogsheet": "/dialogsheet",
    "macrosheet": "/xlMacrosheet",
    "sharedStrings": "/sharedStrings",
    "styles": "/styles",
    "calcChain": "/calcChain",
    "externalLink": "/externalLink",
    "pivotCacheDefinition": "/pivotCacheDefinition",
    "vbaProject": "/vbaProject",
    "table": "/table",
    "comments": "/comments",
    "threadedComment": "/threadedComment",
    "drawing": "/drawing",
    "vmlDrawing": "/vmlDrawing",
    "pivotTable": "/pivotTable",
    "slicer": "/slicer",
    "hyperlink": "/hyperlink",
}

# Built-in number formats that display dates/times (ECMA-376 §18.8.30 + East-Asian locale ids).
BUILTIN_DATE_FORMATS = frozenset({*range(14, 23), *range(27, 37), 45, 46, 47, *range(50, 59)})
BUILTIN_FORMATS = {
    0: "General",
    1: "0",
    2: "0.00",
    3: "#,##0",
    4: "#,##0.00",
    9: "0%",
    10: "0.00%",
    11: "0.00E+00",
    12: "# ?/?",
    13: "# ??/??",
    14: "mm-dd-yy",
    15: "d-mmm-yy",
    16: "d-mmm",
    17: "mmm-yy",
    18: "h:mm AM/PM",
    19: "h:mm:ss AM/PM",
    20: "h:mm",
    21: "h:mm:ss",
    22: "m/d/yy h:mm",
    37: "#,##0 ;(#,##0)",
    38: "#,##0 ;[Red](#,##0)",
    39: "#,##0.00;(#,##0.00)",
    40: "#,##0.00;[Red](#,##0.00)",
    45: "mm:ss",
    46: "[h]:mm:ss",
    47: "mmss.0",
    48: "##0.0E+0",
    49: "@",
}
_ESC = re.compile(r"_x([0-9A-Fa-f]{4})_")


def decode_ooxml_text(value: str) -> str:
    """Undo the ``_xHHHH_`` escaping Excel uses for characters XML cannot carry."""
    if "_x" not in value:
        return value
    return _ESC.sub(lambda m: chr(int(m.group(1), 16)), value)


@dataclass(frozen=True, slots=True)
class Relationship:
    source: str
    id: str
    type: str
    target: str  # resolved part name (or the raw URL when external)
    external: bool

    def is_type(self, key: str) -> bool:
        return self.type.endswith(REL_TYPES[key])


def rels_part_for(part: str) -> str:
    folder, name = posixpath.split(part)
    return posixpath.join(folder, "_rels", f"{name}.rels")


def resolve_target(source_part: str, target: str) -> str:
    if target.startswith("/"):
        resolved = posixpath.normpath(target.lstrip("/"))
    else:
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(source_part), target))
    check_part_name(resolved)
    return resolved


def read_rels(zf: zipfile.ZipFile, source_part: str, names: set[str]) -> list[Relationship]:
    rels_name = rels_part_for(source_part) if source_part else "_rels/.rels"
    if rels_name not in names:
        return []
    root = parse_bytes(zf.read(rels_name), rels_name)
    result: list[Relationship] = []
    for el in root:
        if local(el.tag) != "Relationship":
            continue
        external = el.get("TargetMode") == "External"
        raw = el.get("Target", "")
        target = raw if external else resolve_target(source_part, raw)
        result.append(Relationship(source_part, el.get("Id", ""), el.get("Type", ""), target, external))
    return result


@dataclass(frozen=True, slots=True)
class SheetRef:
    index: int
    name: str
    sheet_id: int
    state: str
    rel_id: str
    part: str | None
    kind: str  # worksheet | chartsheet | dialogsheet | macrosheet | unknown


@dataclass(slots=True)
class WorkbookInfo:
    part: str
    sheets: list[SheetRef]
    date1904: bool
    calc_pr: dict[str, str] | None
    defined_names: list[dict[str, Any]]
    protected: bool
    rels: list[Relationship]
    shared_strings_part: str | None
    styles_part: str | None
    calc_chain_part: str | None
    vba_part: str | None
    external_links: int
    pivot_caches: int


def read_workbook(zf: zipfile.ZipFile, part: str, names: set[str]) -> WorkbookInfo:
    root = parse_bytes(zf.read(part), part)
    rels = read_rels(zf, part, names)
    by_id = {r.id: r for r in rels}
    sheets: list[SheetRef] = []
    date1904 = False
    calc_pr: dict[str, str] | None = None
    defined: list[dict[str, Any]] = []
    protected = False
    for el in root:
        name = local(el.tag)
        if name == "workbookPr":
            date1904 = el.get("date1904", "0").lower() in ("1", "true")
        elif name == "workbookProtection":
            protected = True
        elif name == "calcPr":
            calc_pr = {local(k): v for k, v in el.attrib.items()}
        elif name == "sheets":
            for i, sh in enumerate(x for x in el if local(x.tag) == "sheet"):
                rel = by_id.get(sh.get(R_ID, ""))
                kind = "unknown"
                if rel is not None:
                    for key in ("worksheet", "chartsheet", "dialogsheet", "macrosheet"):
                        if rel.is_type(key):
                            kind = key
                sheets.append(
                    SheetRef(
                        index=i,
                        name=sh.get("name", f"Sheet{i + 1}"),
                        sheet_id=int(sh.get("sheetId", "0") or 0),
                        state=sh.get("state", "visible"),
                        rel_id=sh.get(R_ID, ""),
                        part=rel.target if rel is not None and not rel.external else None,
                        kind=kind,
                    )
                )
        elif name == "definedNames":
            for dn in el:
                if local(dn.tag) != "definedName":
                    continue
                lsid = dn.get("localSheetId")
                defined.append(
                    {
                        "name": dn.get("name", ""),
                        "localSheetId": int(lsid) if lsid is not None and lsid.isdigit() else None,
                        "hidden": dn.get("hidden", "0") in ("1", "true"),
                        "value": dn.text or "",
                    }
                )

    def first(key: str) -> str | None:
        return next((r.target for r in rels if r.is_type(key) and not r.external), None)

    return WorkbookInfo(
        part=part,
        sheets=sheets,
        date1904=date1904,
        calc_pr=calc_pr,
        defined_names=defined,
        protected=protected,
        rels=rels,
        shared_strings_part=first("sharedStrings"),
        styles_part=first("styles"),
        calc_chain_part=first("calcChain"),
        vba_part=first("vbaProject"),
        external_links=sum(1 for r in rels if r.is_type("externalLink")),
        pivot_caches=sum(1 for r in rels if r.is_type("pivotCacheDefinition")),
    )


# ------------------------------------------------------------------------------------------ styles
_QUOTED = re.compile(r'"[^"]*"|\\.|\[[^\]]*\]')
_DATE_TOKENS = re.compile(r"[dmyhs]", re.IGNORECASE)
_ELAPSED = re.compile(r"\[(h+|m+|s+)\]", re.IGNORECASE)


def is_date_format(code: str) -> bool:
    if not code or code.lower() == "general":
        return False
    section = code.split(";", 1)[0]
    if _ELAPSED.search(section):
        return True
    stripped = _QUOTED.sub("", section)
    return bool(_DATE_TOKENS.search(stripped))


@dataclass(slots=True)
class StylesInfo:
    xf_num_fmt: list[int] = field(default_factory=list)
    num_fmts: dict[int, str] = field(default_factory=dict)
    date_styles: frozenset[int] = frozenset()
    text_styles: frozenset[int] = frozenset()

    def format_code(self, style: int | None) -> str | None:
        if style is None or style >= len(self.xf_num_fmt):
            return None
        fid = self.xf_num_fmt[style]
        return self.num_fmts.get(fid, BUILTIN_FORMATS.get(fid))

    def is_date(self, style: int | None) -> bool:
        return style is not None and style in self.date_styles


def read_styles(zf: zipfile.ZipFile, part: str | None) -> StylesInfo:
    if part is None:
        return StylesInfo()
    root = parse_bytes(zf.read(part), part)
    num_fmts: dict[int, str] = {}
    xfs: list[int] = []
    for el in root:
        name = local(el.tag)
        if name == "numFmts":
            for nf in el:
                if local(nf.tag) == "numFmt":
                    try:
                        num_fmts[int(nf.get("numFmtId", "-1"))] = nf.get("formatCode", "")
                    except ValueError:
                        continue
        elif name == "cellXfs":
            for xf in el:
                if local(xf.tag) == "xf":
                    try:
                        xfs.append(int(xf.get("numFmtId", "0")))
                    except ValueError:
                        xfs.append(0)
    dates: set[int] = set()
    texts: set[int] = set()
    for i, fid in enumerate(xfs):
        code = num_fmts.get(fid)
        if (fid in BUILTIN_DATE_FORMATS and code is None) or (code is not None and is_date_format(code)):
            dates.add(i)
        if fid == 49 or code == "@":
            texts.add(i)
    return StylesInfo(
        xf_num_fmt=xfs, num_fmts=num_fmts, date_styles=frozenset(dates), text_styles=frozenset(texts)
    )


# ---------------------------------------------------------------------------------- shared strings
@dataclass(slots=True)
class SharedStrings:
    values: list[str] = field(default_factory=list)
    rich: set[int] = field(default_factory=set)

    def get(self, index: int) -> tuple[str, bool]:
        return self.values[index], index in self.rich


def string_item_text(si: Any) -> tuple[str, bool]:
    """Text of an ``<si>``/``<is>`` element: all ``<t>`` except phonetic runs; rich = has runs."""
    parts: list[str] = []
    rich = False
    for child in si:
        name = local(child.tag)
        if name == "t":
            parts.append(child.text or "")
        elif name == "r":
            rich = True
            for t in child:
                if local(t.tag) == "t":
                    parts.append(t.text or "")
    return decode_ooxml_text("".join(parts)), rich


def read_shared_strings(zf: zipfile.ZipFile, part: str | None) -> SharedStrings:
    sst = SharedStrings()
    if part is None:
        return sst
    with zf.open(part) as fh:
        for _ev, el in iterparse(fh, part, events=("end",)):
            if local(el.tag) != "si":
                continue
            text, rich = string_item_text(el)
            if rich:
                sst.rich.add(len(sst.values))
            sst.values.append(text)
            el.clear()
            while el.getprevious() is not None:
                del el.getparent()[0]
    return sst


def read_table(zf: zipfile.ZipFile, part: str) -> dict[str, Any]:
    root = parse_bytes(zf.read(part), part)
    return {
        "name": root.get("displayName") or root.get("name") or "",
        "ref": root.get("ref", ""),
        "headerRowCount": int(root.get("headerRowCount", "1") or 1),
        "totalsRowCount": int(root.get("totalsRowCount", "0") or 0),
        "part": part,
    }
