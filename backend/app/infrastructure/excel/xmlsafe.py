"""Hardened XML parsing for package parts (EXCEL_PRESERVATION.md §3.1).

* No DTDs, no entity expansion, no network: ``resolve_entities=False``, ``no_network=True``,
  ``load_dtd=False``.
* Any ``<!DOCTYPE`` (or ``<!ENTITY``) in the prolog is rejected outright with ``UnsafeArchiveError``
  before lxml sees the document — OOXML parts never legitimately carry one.
"""

from __future__ import annotations

import re
from typing import IO, Any

from lxml import etree

from app.domain.errors import CorruptFileError, UnsafeArchiveError

_PROLOG_LIMIT = 64 * 1024
_DOCTYPE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


def safe_parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False, huge_tree=False
    )


def check_prolog(head: bytes) -> None:
    """Reject DTDs. ``head`` = the first bytes of the part (at least up to the root element)."""
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = head.decode("utf-16")
        except UnicodeDecodeError:
            text = head[2:].decode("utf-16-le", errors="ignore")
        head = text.encode("utf-8", errors="ignore")
    if _DOCTYPE.search(head[:_PROLOG_LIMIT]):
        raise UnsafeArchiveError("XML part declares a DTD", {"reason": "dtd"})


def parse_bytes(data: bytes, part: str) -> Any:
    """Parse a (small) part fully. Returns the root element."""
    check_prolog(data[:_PROLOG_LIMIT])
    try:
        return etree.fromstring(data, safe_parser())
    except etree.XMLSyntaxError as exc:
        raise CorruptFileError("invalid XML in package part", {"part": part}) from exc


class _PrologGuard:
    """File wrapper that checks the first bytes for a DTD before handing data to lxml."""

    def __init__(self, raw: IO[bytes]) -> None:
        self._raw = raw
        self._checked = False

    def read(self, size: int = -1) -> bytes:
        data = self._raw.read(size)
        if not self._checked:
            self._checked = True
            head = data
            while len(head) < 4096:
                more = self._raw.read(4096)
                if not more:
                    break
                head += more
            check_prolog(head)
            return head
        return data


def iterparse(stream: IO[bytes], part: str, events: tuple[str, ...] = ("end",), tag: Any = None) -> Any:
    """Streaming parse with the same hardening as ``parse_bytes``."""
    try:
        return etree.iterparse(
            _PrologGuard(stream),
            events=events,
            tag=tag,
            resolve_entities=False,
            no_network=True,
            load_dtd=False,
            huge_tree=False,
            remove_blank_text=False,
        )
    except etree.XMLSyntaxError as exc:  # pragma: no cover - raised lazily during iteration
        raise CorruptFileError("invalid XML in package part", {"part": part}) from exc


def local(tag: object) -> str:
    """Local name of an lxml tag ("{ns}row" → "row"); comments/PIs → ""."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]
