"""Content-based format detection and container safety checks (EXCEL_PRESERVATION.md §3.1).

Runs before anything else touches the file. The format is decided from the bytes, never from the
extension; a mismatch is reported as a warning.
"""

from __future__ import annotations

import posixpath
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from app.domain.entities.files import FileFormat
from app.domain.errors import CorruptFileError, UnsafeArchiveError, UnsupportedFormatError
from app.infrastructure.excel.xmlsafe import local, parse_bytes

ZIP_MAGIC = b"PK\x03\x04"
CFB_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
ENCRYPTED_PACKAGE = "EncryptedPackage".encode("utf-16-le")
WORKBOOK_STREAM = "Workbook".encode("utf-16-le")
BOOK_STREAM = "Book".encode("utf-16-le")

CT_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
CT_XLSM = "application/vnd.ms-excel.sheet.macroEnabled.main+xml"
CT_XLSB = "application/vnd.ms-excel.sheet.binary.macroEnabled.main"
CT_TEMPLATES = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml",
    "application/vnd.ms-excel.template.macroEnabled.main+xml",
)
REL_OFFICE_DOC = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
    "http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument",
)
STRICT_NS = "http://purl.oclc.org/ooxml/spreadsheetml/main"


@dataclass(frozen=True, slots=True)
class SafetyLimits:
    max_parts: int = 10_000
    max_total_uncompressed: int = 2 * 1024**3
    max_ratio: float = 200.0
    ratio_min_size: int = 1024 * 1024  # small parts compress extremely well; ignore below 1 MB


@dataclass(frozen=True, slots=True)
class ProbeResult:
    format: FileFormat
    warnings: tuple[str, ...] = field(default_factory=tuple)
    main_part: str | None = None  # OOXML: the workbook part ("xl/workbook.xml")


def _ext_matches(fmt: FileFormat, declared_ext: str) -> bool:
    return declared_ext.lower().lstrip(".") == fmt.value


def probe(path: Path, declared_ext: str, limits: SafetyLimits | None = None) -> ProbeResult:
    limits = limits or SafetyLimits()
    with path.open("rb") as fh:
        head = fh.read(8)
    if head.startswith(ZIP_MAGIC):
        fmt, main = _probe_zip(path, limits)
    elif head.startswith(CFB_MAGIC):
        fmt, main = _probe_cfb(path), None
    elif declared_ext.lower().lstrip(".") == "csv" and _looks_like_text(path):
        fmt, main = FileFormat.CSV, None
    else:
        raise UnsupportedFormatError("unrecognised file content", {"reason": "unknown"})
    warnings = () if _ext_matches(fmt, declared_ext) else ("EXTENSION_MISMATCH",)
    return ProbeResult(format=fmt, warnings=warnings, main_part=main)


def _looks_like_text(path: Path) -> bool:
    with path.open("rb") as fh:
        sample = fh.read(64 * 1024)
    if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        return True  # UTF-16 with BOM
    if not sample:
        return True
    return b"\x00" not in sample


def _probe_cfb(path: Path) -> FileFormat:
    """Compound File: legacy XLS, or an OOXML file encrypted with a password."""
    # Header + at least one FAT sector + one directory sector, in whole 512-byte sectors.
    size = path.stat().st_size
    if size < 3 * 512 or size % 512:
        raise CorruptFileError("truncated compound file", {"reason": "truncated"})
    has_workbook = False
    tail = b""
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            window = tail + chunk
            if ENCRYPTED_PACKAGE in window:
                raise UnsupportedFormatError("file is encrypted", {"reason": "encrypted"})
            if WORKBOOK_STREAM in window or BOOK_STREAM in window:
                has_workbook = True
            tail = chunk[-64:]
    if not has_workbook:
        raise UnsupportedFormatError("compound file without a workbook stream", {"reason": "not_excel"})
    return FileFormat.XLS


def check_part_name(name: str) -> None:
    if (
        not name
        or "\\" in name
        or "\x00" in name
        or name.startswith("/")
        or (len(name) > 1 and name[1] == ":")
        or any(seg == ".." for seg in name.split("/"))
    ):
        raise UnsafeArchiveError("dangerous part name", {"reason": "part_name"})


def _probe_zip(path: Path, limits: SafetyLimits) -> tuple[FileFormat, str]:
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise CorruptFileError("damaged zip container", {"reason": "bad_zip"}) from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_parts:
            raise UnsafeArchiveError("too many parts", {"reason": "part_count", "count": len(infos)})
        seen: set[str] = set()
        total = 0
        for info in infos:
            check_part_name(info.filename)
            key = info.filename.lower()
            if key in seen:
                raise UnsafeArchiveError("duplicate part name", {"reason": "duplicate_part"})
            seen.add(key)
            if info.flag_bits & 0x1:
                raise UnsupportedFormatError("encrypted zip entry", {"reason": "encrypted"})
            total += info.file_size
            if total > limits.max_total_uncompressed:
                raise UnsafeArchiveError("uncompressed size too large", {"reason": "total_size"})
            if info.file_size >= limits.ratio_min_size:
                ratio = info.file_size / max(info.compress_size, 1)
                if ratio > limits.max_ratio:
                    raise UnsafeArchiveError("suspicious compression ratio", {"reason": "ratio"})
        names = {i.filename for i in infos}
        if "mimetype" in names:
            mime = zf.read("mimetype")[:200]
            if b"opendocument" in mime:
                raise UnsupportedFormatError("OpenDocument spreadsheet", {"reason": "ods"})
        if "[Content_Types].xml" not in names:
            raise UnsupportedFormatError("not an OOXML package", {"reason": "not_ooxml"})
        main = _main_part(zf, names)
        overrides = _content_type_overrides(zf.read("[Content_Types].xml"))
        ctype = overrides.get(main.lower())
        if ctype == CT_XLSB or main.lower().endswith(".bin"):
            raise UnsupportedFormatError("binary workbook (XLSB)", {"reason": "xlsb"})
        if ctype in CT_TEMPLATES:
            raise UnsupportedFormatError("Excel template", {"reason": "template"})
        if ctype == CT_XLSM:
            fmt = FileFormat.XLSM
        elif ctype == CT_XLSX:
            fmt = FileFormat.XLSX
        else:
            raise UnsupportedFormatError("not a spreadsheet package", {"reason": "not_spreadsheet"})
        if main not in names:
            raise CorruptFileError("workbook part missing", {"reason": "missing_workbook"})
        with zf.open(main) as fh:
            head = fh.read(4096)
        if STRICT_NS.encode() in head:
            raise UnsupportedFormatError("Strict Open XML workbook", {"reason": "strict"})
        _scan_prologs(zf, infos)
        return fmt, main


PROLOG_BYTES = 4096
_DOCTYPE = (b"<!DOCTYPE", "<!DOCTYPE".encode("utf-16-le"), "<!DOCTYPE".encode("utf-16-be"))


def _scan_prologs(zf: zipfile.ZipFile, infos: list[zipfile.ZipInfo]) -> None:
    """Refuse DTDs at upload time: a DOCTYPE can only appear in the prolog, so the first bytes of
    every XML part are enough. (The hardened parser rejects DTDs again during inspection.)"""
    for info in infos:
        if not info.filename.lower().endswith((".xml", ".rels", ".vml")):
            continue
        try:
            with zf.open(info) as fh:
                head = fh.read(PROLOG_BYTES)
        except (zipfile.BadZipFile, OSError, EOFError, zlib.error) as exc:
            raise CorruptFileError("damaged zip entry", {"reason": "bad_entry"}) from exc
        if any(marker in head for marker in _DOCTYPE):
            raise UnsafeArchiveError("XML part declares a DTD", {"reason": "dtd"})


def _main_part(zf: zipfile.ZipFile, names: set[str]) -> str:
    if "_rels/.rels" not in names:
        raise CorruptFileError("package relationships missing", {"reason": "missing_rels"})
    root = parse_bytes(zf.read("_rels/.rels"), "_rels/.rels")
    for rel in root:
        if local(rel.tag) != "Relationship":
            continue
        if rel.get("Type") in REL_OFFICE_DOC:
            if rel.get("Type", "").startswith("http://purl.oclc.org"):
                raise UnsupportedFormatError("Strict Open XML workbook", {"reason": "strict"})
            target = str(rel.get("Target", ""))
            part = posixpath.normpath(target.lstrip("/"))
            check_part_name(part)
            return part
    raise UnsupportedFormatError("package has no main document", {"reason": "not_spreadsheet"})


def _content_type_overrides(data: bytes) -> dict[str, str]:
    root = parse_bytes(data, "[Content_Types].xml")
    result: dict[str, str] = {}
    for el in root:
        if local(el.tag) == "Override":
            result[el.get("PartName", "").lstrip("/").lower()] = el.get("ContentType", "")
    return result


def content_types(data: bytes) -> tuple[dict[str, str], dict[str, str]]:
    """(defaults by extension, overrides by part name lower-case)."""
    root = parse_bytes(data, "[Content_Types].xml")
    defaults: dict[str, str] = {}
    overrides: dict[str, str] = {}
    for el in root:
        name = local(el.tag)
        if name == "Default":
            defaults[el.get("Extension", "").lower()] = el.get("ContentType", "")
        elif name == "Override":
            overrides[el.get("PartName", "").lstrip("/").lower()] = el.get("ContentType", "")
    return defaults, overrides
