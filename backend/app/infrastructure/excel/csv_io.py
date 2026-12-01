"""CSV import and CsvLinePatcher (EXCEL_PRESERVATION.md §7.3).

* Encoding: BOM first (UTF-8/UTF-16), then strict UTF-8, then charset-normalizer's best guess
  (typically Windows-1256 for Arabic). The file is editable only if decode→encode reproduces the
  exact original bytes; otherwise it is imported read-only.
* Values are never type-converted: every field is text (leading zeros and long ids survive).
* Patching re-encodes only the edited records; every other byte is copied through unchanged.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from charset_normalizer import from_bytes

from app.domain.errors import CorruptFileError, PreservationRiskBlockedError, VerificationFailedError

BOMS: tuple[tuple[bytes, str], ...] = (
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)
DELIMITERS = (",", ";", "\t", "|")


@dataclass(frozen=True, slots=True)
class CsvDialect:
    encoding: str
    bom: str  # hex of the BOM bytes ("" when absent)
    delimiter: str
    quotechar: str
    line_ending: str  # "\r\n" | "\n" | "\r"
    trailing_newline: bool
    roundtrip: bool  # decode→encode reproduces the original bytes exactly

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_json(data: dict[str, Any]) -> CsvDialect:
        return CsvDialect(**data)


@dataclass(frozen=True, slots=True)
class CsvRecord:
    index: int  # 1-based record number (= the "row" of the record)
    start: int  # offsets in the decoded text (without BOM)
    end: int  # end of the record content, before its line terminator
    fields: list[str]
    quoted: list[bool]


def decode(raw: bytes) -> tuple[str, str, bytes]:
    """(text, encoding, bom)."""
    for bom, enc in BOMS:
        if raw.startswith(bom):
            try:
                return raw[len(bom) :].decode(enc), enc, bom
            except UnicodeDecodeError as exc:
                raise CorruptFileError("text does not match its byte-order mark", {"encoding": enc}) from exc
    try:
        return raw.decode("utf-8"), "utf-8", b""
    except UnicodeDecodeError:
        pass
    best = from_bytes(raw[: 4 * 1024 * 1024], cp_isolation=["cp1256", "cp1252", "iso8859_6", "utf_16"]).best()
    if best is None or best.encoding is None:
        raise CorruptFileError("unknown text encoding", {"reason": "encoding"})
    encoding = best.encoding
    try:
        return raw.decode(encoding), encoding, b""
    except UnicodeDecodeError as exc:
        raise CorruptFileError("unknown text encoding", {"reason": "encoding"}) from exc


def _line_ending(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    if crlf >= lf and crlf >= cr and crlf:
        return "\r\n"
    if cr > lf:
        return "\r"
    return "\n"


def sniff(raw: bytes) -> tuple[str, CsvDialect]:
    text, encoding, bom = decode(raw)
    roundtrip = bom + text.encode(encoding) == raw
    sample = text[: 64 * 1024]
    best, best_score = ",", -1.0
    for d in DELIMITERS:
        counts = [len(r.fields) for r in parse(sample, d) if any(r.fields)][:50]
        if len(counts) >= 2 and counts[-1] != counts[0]:
            counts = counts[:-1]  # last sampled record may be cut by the sample window
        if not counts or max(counts) < 2:
            continue
        consistency = counts.count(counts[0]) / len(counts)
        score = consistency * 10 + min(counts[0], 50) / 50
        if score > best_score:
            best, best_score = d, score
    dialect = CsvDialect(
        encoding=encoding,
        bom=bom.hex(),
        delimiter=best,
        quotechar='"',
        line_ending=_line_ending(sample),
        trailing_newline=text.endswith(("\n", "\r")),
        roundtrip=roundtrip,
    )
    return text, dialect


def parse(text: str, delimiter: str, quotechar: str = '"') -> Iterator[CsvRecord]:
    """RFC 4180 parser that keeps record offsets (quoted fields may span lines)."""
    n = len(text)
    i = 0
    index = 0
    while i < n:
        start = i
        fields: list[str] = []
        quoted: list[bool] = []
        while True:
            if i < n and text[i] == quotechar:
                i += 1
                buf: list[str] = []
                while True:
                    j = text.find(quotechar, i)
                    if j < 0:
                        raise CorruptFileError("unterminated quoted field", {"record": index + 1})
                    buf.append(text[i:j])
                    if j + 1 < n and text[j + 1] == quotechar:
                        buf.append(quotechar)
                        i = j + 2
                        continue
                    i = j + 1
                    break
                fields.append("".join(buf))
                quoted.append(True)
                # tolerate junk between the closing quote and the delimiter (kept verbatim on copy)
                while i < n and text[i] not in (delimiter, "\n", "\r"):
                    i += 1
            else:
                j = i
                while j < n and text[j] not in (delimiter, "\n", "\r"):
                    j += 1
                fields.append(text[i:j])
                quoted.append(False)
                i = j
            if i < n and text[i] == delimiter:
                i += 1
                continue
            break
        end = i
        if i < n and text[i] == "\r":
            i += 1
        if i < n and text[i] == "\n":
            i += 1
        index += 1
        yield CsvRecord(index=index, start=start, end=end, fields=fields, quoted=quoted)


def _encode_field(value: str, was_quoted: bool, delimiter: str, quotechar: str) -> str:
    needs = was_quoted or any(ch in value for ch in (delimiter, quotechar, "\n", "\r"))
    if not needs:
        return value
    return quotechar + value.replace(quotechar, quotechar * 2) + quotechar


def patch_text(text: str, dialect: CsvDialect, edits: dict[int, dict[int, str]]) -> str:
    """Rebuild only the edited records. ``edits``: record index → {1-based column: new text}."""
    out: list[str] = []
    cursor = 0
    remaining = dict(edits)
    for rec in parse(text, dialect.delimiter, dialect.quotechar):
        if not remaining:
            break
        changes = remaining.pop(rec.index, None)
        if changes is None:
            continue
        fields = list(rec.fields)
        quoted = list(rec.quoted)
        for col, value in changes.items():
            while len(fields) < col:
                fields.append("")
                quoted.append(False)
            fields[col - 1] = value
        line = dialect.delimiter.join(
            _encode_field(v, q, dialect.delimiter, dialect.quotechar)
            for v, q in zip(fields, quoted, strict=True)
        )
        out.append(text[cursor : rec.start])
        out.append(line)
        cursor = rec.end
    if remaining:
        raise PreservationRiskBlockedError("record not found", {"reason": "csv_record_missing"})
    out.append(text[cursor:])
    return "".join(out)


def write_patched_csv(src: Path, dst: Path, dialect: CsvDialect, edits: dict[int, dict[int, str]]) -> str:
    raw = src.read_bytes()
    bom = bytes.fromhex(dialect.bom)
    text = raw[len(bom) :].decode(dialect.encoding)
    new_text = patch_text(text, dialect, edits)
    try:
        data = bom + new_text.encode(dialect.encoding)
    except UnicodeEncodeError as exc:
        raise PreservationRiskBlockedError(
            "value cannot be represented in the file encoding",
            {"reason": "csv_unencodable", "encoding": dialect.encoding},
        ) from exc
    import os

    with dst.open("xb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    return hashlib.sha256(data).hexdigest()


def verify_csv(
    src: Path, staged: Path, dialect: CsvDialect, edits: dict[int, dict[int, str]]
) -> dict[str, Any]:
    """§7.3 / TEST R: same record count; unedited records byte-identical; edited fields as requested."""
    bom = bytes.fromhex(dialect.bom)
    a_raw, b_raw = src.read_bytes(), staged.read_bytes()
    if not b_raw.startswith(bom) or (not bom and any(b_raw.startswith(x) for x, _e in BOMS)):
        raise VerificationFailedError("BOM changed", {"check": "bom"})
    a = a_raw[len(bom) :].decode(dialect.encoding)
    b = b_raw[len(bom) :].decode(dialect.encoding)
    ra = list(parse(a, dialect.delimiter, dialect.quotechar))
    rb = list(parse(b, dialect.delimiter, dialect.quotechar))
    if len(ra) != len(rb):
        raise VerificationFailedError("record count changed", {"check": "record_count"})
    for x, y in zip(ra, rb, strict=True):
        tail_a = a[x.end : (ra[x.index].start if x.index < len(ra) else len(a))]
        tail_b = b[y.end : (rb[y.index].start if y.index < len(rb) else len(b))]
        if tail_a != tail_b:
            raise VerificationFailedError(
                "line terminator changed", {"check": "line_endings", "record": x.index}
            )
        changes = edits.get(x.index)
        if changes is None:
            if a[x.start : x.end] != b[y.start : y.end]:
                raise VerificationFailedError(
                    "untouched record changed", {"check": "record_bytes", "record": x.index}
                )
            continue
        for col in range(1, max(len(x.fields), len(y.fields)) + 1):
            new = y.fields[col - 1] if col <= len(y.fields) else ""
            if col in changes:
                if new != changes[col]:
                    raise VerificationFailedError(
                        "target value mismatch", {"check": "target_value", "record": x.index}
                    )
            elif new != (x.fields[col - 1] if col <= len(x.fields) else ""):
                raise VerificationFailedError(
                    "non-target field changed", {"check": "non_target", "record": x.index}
                )
    return {
        "passed": True,
        "checks": ["bom", "record_count", "line_endings", "record_bytes", "target_value"],
        "recordsCompared": len(ra),
        "cellsVerified": sum(len(v) for v in edits.values()),
    }


def record_rows(text: str, dialect: CsvDialect) -> Iterator[tuple[CsvRecord, str]]:
    """Records with a fingerprint of their raw text (used by the manifest)."""
    for rec in parse(text, dialect.delimiter, dialect.quotechar):
        fp = hashlib.sha256(f"{rec.index}\x1e{text[rec.start : rec.end]}".encode()).hexdigest()
        yield rec, fp


def is_blank(fields: Sequence[str]) -> bool:
    return all(not f for f in fields)
