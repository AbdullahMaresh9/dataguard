"""Cleaning rules (SRS FR-04, ADR-019). Pure: a rule chain turns a cell value into a *proposal*.

Nothing here changes data. A proposal carries the original and proposed value and the rules that
changed it; it becomes an operation only after the user approves it (FR-04.07/08).

* Only plain text cells are cleaned (``t == "s"``). Numbers, dates, booleans, errors and formulas
  are never touched — a formula's text is not data.
* Rules run in their configured order; ``applied`` lists the rules that actually changed the text.
* Line breaks inside a cell are preserved (FR-04.02): whitespace rules work line by line.
* ``numeric_text`` and ``date_format`` change the cell *type*; they never run on CSV files (CSV is
  text-only) and never touch identifiers: leading zeros and numbers longer than 15 significant
  digits stay text (FR-04.05).
* Arabic rules reuse ``text.arabic``. A rule that would only re-compose Unicode (NFC) without its
  own change is not a change (no "phantom" proposals).
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

from app.domain.rules.text.arabic import ArabicRule, invisible_characters, normalize_arabic
from app.domain.value_objects.cell import CellValue, cell_to_dict


class CleaningRuleType(StrEnum):
    TRIM = "trim"
    COLLAPSE_SPACES = "collapse_spaces"
    NBSP = "nbsp"
    INVISIBLE_CHARS = "invisible_chars"
    BIDI_MARKS = "bidi_marks"
    ALEF_NORMALIZE = "alef_normalize"
    ALEF_MAQSURA = "alef_maqsura"
    TAA_MARBUTA = "taa_marbuta"
    HAMZA_CARRIERS = "hamza_carriers"
    TATWEEL = "tatweel"
    DIACRITICS = "diacritics"
    ARABIC_DIGITS = "arabic_digits"
    PERSIAN_LETTERS = "persian_letters"
    PRESENTATION_FORMS = "presentation_forms"
    NUMERIC_TEXT = "numeric_text"
    DATE_FORMAT = "date_format"
    CUSTOM_REGEX_REPLACE = "custom_regex_replace"


# SRS FR-04.04 table, "cleaning" column: enabled as proposals by default. Everything else (letter
# normalisation, digits, taa marbuta...) is off until the user enables it explicitly.
CLEANING_DEFAULT_ENABLED: frozenset[CleaningRuleType] = frozenset(
    {
        CleaningRuleType.TRIM,
        CleaningRuleType.COLLAPSE_SPACES,
        CleaningRuleType.NBSP,
        CleaningRuleType.INVISIBLE_CHARS,
        CleaningRuleType.BIDI_MARKS,
        CleaningRuleType.TATWEEL,
    }
)
# Default order of the chain (whitespace last so that removed marks do not leave double spaces).
CLEANING_DEFAULT_ORDER: tuple[CleaningRuleType, ...] = (
    CleaningRuleType.PRESENTATION_FORMS,
    CleaningRuleType.INVISIBLE_CHARS,
    CleaningRuleType.BIDI_MARKS,
    CleaningRuleType.TATWEEL,
    CleaningRuleType.DIACRITICS,
    CleaningRuleType.ALEF_NORMALIZE,
    CleaningRuleType.ALEF_MAQSURA,
    CleaningRuleType.HAMZA_CARRIERS,
    CleaningRuleType.TAA_MARBUTA,
    CleaningRuleType.PERSIAN_LETTERS,
    CleaningRuleType.ARABIC_DIGITS,
    CleaningRuleType.NBSP,
    CleaningRuleType.COLLAPSE_SPACES,
    CleaningRuleType.TRIM,
    CleaningRuleType.NUMERIC_TEXT,
    CleaningRuleType.DATE_FORMAT,
    CleaningRuleType.CUSTOM_REGEX_REPLACE,
)

_ARABIC: dict[CleaningRuleType, ArabicRule] = {
    CleaningRuleType.ALEF_NORMALIZE: ArabicRule.ALEF_NORMALIZE,
    CleaningRuleType.ALEF_MAQSURA: ArabicRule.ALEF_MAQSURA,
    CleaningRuleType.TAA_MARBUTA: ArabicRule.TAA_MARBUTA,
    CleaningRuleType.HAMZA_CARRIERS: ArabicRule.HAMZA_CARRIERS,
    CleaningRuleType.TATWEEL: ArabicRule.TATWEEL,
    CleaningRuleType.DIACRITICS: ArabicRule.DIACRITICS,
    CleaningRuleType.ARABIC_DIGITS: ArabicRule.ARABIC_DIGITS,
    CleaningRuleType.PERSIAN_LETTERS: ArabicRule.PERSIAN_LETTERS,
    CleaningRuleType.PRESENTATION_FORMS: ArabicRule.PRESENTATION_FORMS,
    CleaningRuleType.BIDI_MARKS: ArabicRule.BIDI_MARKS,
}

_TYPE_CHANGING = frozenset({CleaningRuleType.NUMERIC_TEXT, CleaningRuleType.DATE_FORMAT})
_NBSP = str.maketrans({"\u00a0": " ", "\u202f": " ", "\u2007": " "})
_SPACES = re.compile(r"[ \t]{2,}")
_PLAIN_NUMBER = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$")
_THOUSANDS_NUMBER = re.compile(r"^-?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?$")
_DATE_PARTS = re.compile(r"^(\d{1,4})[/\-.](\d{1,2})[/\-.](\d{1,4})$")
MAX_SIGNIFICANT_DIGITS = 15
MAX_PATTERN = 500
IDENTIFIER_TYPES = frozenset({"identifier", "phone"})


@dataclass(frozen=True, slots=True)
class CleaningStep:
    rule_type: CleaningRuleType
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CleaningContext:
    """What the engine knows about the column being cleaned."""

    file_format: str = "xlsx"
    inferred_type: str | None = None  # worksheet_columns.inferred_type


@dataclass(frozen=True, slots=True)
class CleaningResult:
    proposed: CellValue
    applied: tuple[CleaningRuleType, ...]


class CleaningConfigError(ValueError):
    def __init__(self, rule_type: str, reason: str) -> None:
        super().__init__(f"{rule_type}: {reason}")
        self.rule_type = rule_type
        self.reason = reason


def check_params(rule_type: CleaningRuleType, params: dict[str, Any]) -> dict[str, Any]:
    """Validated, normalised parameters for one rule (raises ``CleaningConfigError``)."""
    if rule_type is CleaningRuleType.INVISIBLE_CHARS:
        return {"includeJoiners": bool(params.get("includeJoiners", False))}
    if rule_type is CleaningRuleType.NUMERIC_TEXT:
        return {
            "allowThousands": bool(params.get("allowThousands", False)),
            "skipIdentifierColumns": bool(params.get("skipIdentifierColumns", True)),
        }
    if rule_type is CleaningRuleType.DATE_FORMAT:
        order = str(params.get("inputOrder", "DMY"))
        output = str(params.get("output", "iso_text"))
        if order not in ("DMY", "MDY", "YMD"):
            raise CleaningConfigError(rule_type, "inputOrder")
        if output not in ("iso_text", "date"):
            raise CleaningConfigError(rule_type, "output")
        return {"inputOrder": order, "output": output}
    if rule_type is CleaningRuleType.CUSTOM_REGEX_REPLACE:
        pattern = str(params.get("pattern", ""))
        replacement = str(params.get("replacement", ""))
        if not pattern or len(pattern) > MAX_PATTERN or len(replacement) > MAX_PATTERN:
            raise CleaningConfigError(rule_type, "pattern")
        try:
            compiled = re.compile(pattern)
            compiled.sub(replacement, "")  # bad group references fail here, not during a run
        except (re.error, IndexError) as exc:
            raise CleaningConfigError(rule_type, "pattern") from exc
        return {"pattern": pattern, "replacement": replacement}
    return {}


def _strip_lines(text: str) -> str:
    """Trim the cell and every line inside it; line breaks themselves are kept (FR-04.02)."""
    return "\n".join(line.strip(" \t") for line in text.strip().split("\n"))


def _collapse(text: str) -> str:
    return "\n".join(_SPACES.sub(" ", line) for line in text.split("\n"))


def _remove_invisible(text: str, include_joiners: bool) -> str:
    rules = {ArabicRule.ZERO_WIDTH}
    if include_joiners:
        rules.add(ArabicRule.ZERO_WIDTH_JOINERS)
    return _arabic(text, frozenset(rules))


def _arabic(text: str, rules: frozenset[ArabicRule]) -> str:
    out = normalize_arabic(text, rules)
    # normalize_arabic composes (NFC) first; that alone is not this rule's change.
    if out != text and out == unicodedata.normalize("NFC", text):
        return text
    return out


def _significant_digits(number: str) -> int:
    digits = number.lstrip("-").replace(".", "").lstrip("0")
    return len(digits.rstrip("0")) if "." in number else len(digits)


def _numeric(text: str, params: dict[str, Any], ctx: CleaningContext) -> CellValue | None:
    if params.get("skipIdentifierColumns", True) and ctx.inferred_type in IDENTIFIER_TYPES:
        return None
    candidate = text.strip()
    if params.get("allowThousands") and _THOUSANDS_NUMBER.match(candidate):
        candidate = candidate.replace(",", "")
    if not _PLAIN_NUMBER.match(candidate):
        return None  # includes leading zeros ("0123"): identifiers stay text
    if _significant_digits(candidate) > MAX_SIGNIFICANT_DIGITS:
        return None  # Excel would lose precision
    return CellValue("n", candidate)


def parse_date_text(text: str, order: str) -> date | None:
    m = _DATE_PARTS.match(text.strip())
    if not m:
        return None
    a, b, c = m.groups()
    if order == "YMD":
        y, mo, d = a, b, c
    elif order == "DMY":
        d, mo, y = a, b, c
    else:
        mo, d, y = a, b, c
    if len(y) != 4:  # two-digit years are ambiguous: never guessed
        return None
    try:
        return date(int(y), int(mo), int(d))
    except ValueError:
        return None


def _date(text: str, params: dict[str, Any]) -> CellValue | None:
    parsed = parse_date_text(text, str(params.get("inputOrder", "DMY")))
    if parsed is None:
        return None
    iso = parsed.isoformat()
    if params.get("output") == "date":
        return CellValue("d", iso)
    return None if iso == text else CellValue("s", iso)


def _apply_text(step: CleaningStep, text: str) -> str:
    rt = step.rule_type
    if rt is CleaningRuleType.TRIM:
        return _strip_lines(text)
    if rt is CleaningRuleType.COLLAPSE_SPACES:
        return _collapse(text)
    if rt is CleaningRuleType.NBSP:
        return text.translate(_NBSP)
    if rt is CleaningRuleType.INVISIBLE_CHARS:
        return _remove_invisible(text, bool(step.params.get("includeJoiners", False)))
    if rt is CleaningRuleType.CUSTOM_REGEX_REPLACE:
        return re.sub(str(step.params["pattern"]), str(step.params.get("replacement", "")), text)
    arabic = _ARABIC.get(rt)
    if arabic is not None:
        return _arabic(text, frozenset({arabic}))
    return text


def clean_value(
    value: CellValue | None, steps: Sequence[CleaningStep], ctx: CleaningContext = CleaningContext()
) -> CleaningResult | None:
    """The proposal for one cell, or ``None`` when nothing would change."""
    if value is None or value.t != "s" or not value.raw:
        return None
    text = value.raw
    applied: list[CleaningRuleType] = []
    typed: CellValue | None = None
    for step in steps:
        if step.rule_type in _TYPE_CHANGING:
            if ctx.file_format == "csv" or typed is not None:
                continue
            if step.rule_type is CleaningRuleType.NUMERIC_TEXT:
                typed = _numeric(text, step.params, ctx)
            else:
                result = _date(text, step.params)
                if result is not None and result.t == "s":
                    text = result.raw
                    applied.append(step.rule_type)
                    continue
                typed = result
            if typed is not None:
                applied.append(step.rule_type)
            continue
        if typed is not None:
            continue  # the value is no longer text
        new = _apply_text(step, text)
        if new != text:
            text = new
            applied.append(step.rule_type)
    if not applied:
        return None
    proposed = typed if typed is not None else CellValue("s", text)
    if proposed.t == "s" and proposed.raw == "":
        proposed = CellValue("z")  # only invisible characters / spaces: the cell becomes empty
    if proposed.t == value.t and proposed.raw == value.raw:
        return None
    return CleaningResult(proposed=proposed, applied=tuple(applied))


def describe_invisible(text: str) -> list[dict[str, Any]]:
    """Invisible / direction characters with their Unicode names (FR-04.03 display)."""
    return [
        {"index": i, "codepoint": f"U+{ord(text[i]):04X}", "name": name}
        for i, name in invisible_characters(text)
    ]


def order_steps(steps: Sequence[CleaningStep]) -> list[CleaningStep]:
    """Steps in the safe canonical order (``CLEANING_DEFAULT_ORDER``) whatever order the profile
    lists them in; each rule type once (the first occurrence wins)."""
    rank = {rt: i for i, rt in enumerate(CLEANING_DEFAULT_ORDER)}
    unique: dict[CleaningRuleType, CleaningStep] = {}
    for step in steps:
        unique.setdefault(step.rule_type, step)
    return sorted(unique.values(), key=lambda st: rank.get(st.rule_type, len(rank)))


def default_chain() -> list[CleaningStep]:
    return [CleaningStep(rt) for rt in CLEANING_DEFAULT_ORDER if rt in CLEANING_DEFAULT_ENABLED]


def value_hash(cell: CellValue | None) -> str:
    """Fingerprint of a cell's content (style ignored) used to detect stale proposals (FR-04.09)."""
    if cell is None or cell.is_empty:
        payload = '{"t":"z"}'
    else:
        data = cell_to_dict(cell)
        data.pop("s", None)
        payload = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
