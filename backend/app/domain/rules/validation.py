"""Validation rules (SRS FR-05). Pure: rules look at cell values and report *issues*; they never
change data.

* Per-cell rules: ``check_cell`` returns an ``IssueHit`` or ``None`` (passed).
* Column rules that need every value first (``unique``) use ``UniqueTracker``.
* ``cross_field`` compares two cells of the same row (``check_cross``).
* Explanations are translation keys + params. A short name is reported as "needs review": the
  number of words alone never proves that a name is wrong (FR-05.04).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from app.domain.rules.cleaning import MAX_SIGNIFICANT_DIGITS, parse_date_text
from app.domain.rules.text.arabic import (
    MATCHING_DEFAULT,
    ArabicRule,
    invisible_characters,
    normalize_arabic,
)
from app.domain.value_objects.cell import CellValue


class ValidationRuleType(StrEnum):
    REQUIRED = "required"
    EMPTY_CELL = "empty_cell"
    TEXT_LENGTH = "text_length"
    WORD_COUNT = "word_count"
    NAME_COMPLETENESS = "name_completeness"
    NUMERIC_RANGE = "numeric_range"
    DATE_VALID = "date_valid"
    EMAIL = "email"
    PHONE = "phone"
    UNIQUE = "unique"
    ALLOWED_VALUES = "allowed_values"
    REGEX = "regex"
    CUSTOM_COLUMN = "custom_column"
    CROSS_FIELD = "cross_field"
    NUMERIC_PRECISION = "numeric_precision"
    INVISIBLE_CHARS = "invisible_chars"


class Severity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


# Rules that may run on every column of a sheet (scope "sheet") without a target column.
SHEET_WIDE = frozenset(
    {
        ValidationRuleType.EMPTY_CELL,
        ValidationRuleType.NUMERIC_PRECISION,
        ValidationRuleType.INVISIBLE_CHARS,
        ValidationRuleType.TEXT_LENGTH,
        ValidationRuleType.REGEX,
    }
)

DEFAULT_COMPOUND_PREFIXES = (
    "\u0639\u0628\u062f",  # abd
    "\u0623\u0628\u0648",  # abu (hamza)
    "\u0627\u0628\u0648",  # abu
    "\u0623\u0645",  # umm (hamza)
    "\u0627\u0645",  # umm
    "\u0622\u0644",  # al (family)
    "\u0628\u0646",  # bin
    "\u0627\u0628\u0646",  # ibn
    "\u0628\u0646\u062a",  # bint
)
DEFAULT_COMPOUND_SUFFIXES = (
    "\u0627\u0644\u062f\u064a\u0646",  # al-din (e.g. nur al-din)
    "\u0627\u0644\u0644\u0647",  # allah (e.g. fath allah)
)
MAX_PATTERN = 500
MAX_LIST = 1_000
_EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9\-]+)+$")
_NUMBER = re.compile(r"^-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")
_PHONE_SEPARATORS = re.compile(r"[\s\-().]")
_NAME_DIGIT = re.compile(r"\d")
_NAME_ALLOWED = re.compile(r"^[\w\s'\-.\u0600-\u06FF\u0750-\u077F]+$")
_DIGITS = str.maketrans(
    {**{0x0660 + i: str(i) for i in range(10)}, **{0x06F0 + i: str(i) for i in range(10)}}
)
_COMPARE_OPS = ("eq", "ne", "lt", "lte", "gt", "gte", "requiredIf", "emptyIf")
_CONDITIONS = (
    "equals",
    "notEqual",
    "contains",
    "notContains",
    "startsWith",
    "endsWith",
    "gt",
    "gte",
    "lt",
    "lte",
    "blank",
    "notBlank",
)


class RuleConfigError(ValueError):
    def __init__(self, rule_type: str, reason: str) -> None:
        super().__init__(f"{rule_type}: {reason}")
        self.rule_type = rule_type
        self.reason = reason


@dataclass(frozen=True, slots=True)
class IssueHit:
    key: str  # explanation key: validation.issue.<...>
    params: dict[str, Any] = field(default_factory=dict)
    suggestion: CellValue | None = None


# ---------------------------------------------------------------------------------------- helpers
def cell_text(cell: CellValue | None) -> str:
    """The value as the user sees it (formulas by their cached result)."""
    if cell is None:
        return ""
    if cell.t == "f":
        return cell_text(cell.cached)
    if cell.t == "b":
        return "TRUE" if cell.raw == "1" else "FALSE"
    return cell.raw


def effective(cell: CellValue | None) -> CellValue | None:
    return cell.cached if cell is not None and cell.t == "f" else cell


def is_blank(cell: CellValue | None) -> bool:
    return cell_text(cell).strip() == ""


def _number(cell: CellValue | None) -> Decimal | None:
    c = effective(cell)
    if c is None or c.t not in ("n", "s"):
        return None
    raw = c.raw.strip().translate(_DIGITS)
    if not _NUMBER.match(raw):
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _int_param(params: dict[str, Any], name: str, rule: str, low: int = 0, high: int = 100_000) -> int | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise RuleConfigError(rule, name) from exc
    if not low <= number <= high:
        raise RuleConfigError(rule, name)
    return number


def _num_param(params: dict[str, Any], name: str, rule: str) -> str | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RuleConfigError(rule, name) from exc
    if not math.isfinite(number):
        raise RuleConfigError(rule, name)
    return str(value)


def _date_param(params: dict[str, Any], name: str, rule: str) -> str | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    if parse_date_text(str(value), "YMD") is None:
        raise RuleConfigError(rule, name)
    return str(value)


def _words(text: str) -> list[str]:
    return text.split()


def _fold(text: str, case_sensitive: bool, arabic: bool) -> str:
    t = " ".join(text.split())
    if arabic:
        t = normalize_arabic(t, MATCHING_DEFAULT | {ArabicRule.TAA_MARBUTA, ArabicRule.HAMZA_CARRIERS})
    return t if case_sensitive else t.casefold()


def name_parts(text: str, prefixes: Iterable[str], suffixes: Iterable[str]) -> list[str]:
    """Words of a name with compound parts joined: "abd al-rahman" and "nur al-din" are one part."""
    pre = {p.strip() for p in prefixes if p.strip()}
    suf = {s.strip() for s in suffixes if s.strip()}
    words = _words(text)
    parts: list[str] = []
    i = 0
    while i < len(words):
        word = words[i]
        if word in pre and i + 1 < len(words):  # "abd" + next word
            parts.append(f"{word} {words[i + 1]}")
            i += 2
            continue
        if word in suf and parts:  # previous word + "al-din"
            parts[-1] = f"{parts[-1]} {word}"
        else:
            parts.append(word)
        i += 1
    return parts


# --------------------------------------------------------------------------- parameter validation
def check_params(rule_type: ValidationRuleType, params: dict[str, Any]) -> dict[str, Any]:
    """Validated, normalised parameters (raises ``RuleConfigError``)."""
    rt = rule_type.value
    if rule_type in (ValidationRuleType.TEXT_LENGTH, ValidationRuleType.WORD_COUNT):
        lo = _int_param(params, "min", rt)
        hi = _int_param(params, "max", rt)
        if lo is None and hi is None:
            raise RuleConfigError(rt, "min")
        if lo is not None and hi is not None and lo > hi:
            raise RuleConfigError(rt, "max")
        return {"min": lo, "max": hi}
    if rule_type is ValidationRuleType.NAME_COMPLETENESS:
        lo = _int_param(params, "minParts", rt, 1, 20) or 4
        hi = _int_param(params, "maxParts", rt, 1, 20)
        if hi is not None and hi < lo:
            raise RuleConfigError(rt, "maxParts")
        prefixes = params.get("compoundPrefixes", list(DEFAULT_COMPOUND_PREFIXES))
        suffixes = params.get("compoundSuffixes", list(DEFAULT_COMPOUND_SUFFIXES))
        if not isinstance(prefixes, list) or not isinstance(suffixes, list):
            raise RuleConfigError(rt, "compoundPrefixes")
        return {
            "minParts": lo,
            "maxParts": hi,
            "compoundPrefixes": [str(p).strip() for p in prefixes if str(p).strip()][:50],
            "compoundSuffixes": [str(s).strip() for s in suffixes if str(s).strip()][:50],
            "allowDigits": bool(params.get("allowDigits", False)),
        }
    if rule_type is ValidationRuleType.NUMERIC_RANGE:
        lo_n, hi_n = _num_param(params, "min", rt), _num_param(params, "max", rt)
        if lo_n is not None and hi_n is not None and Decimal(lo_n) > Decimal(hi_n):
            raise RuleConfigError(rt, "max")
        return {"min": lo_n, "max": hi_n, "integer": bool(params.get("integer", False))}
    if rule_type is ValidationRuleType.DATE_VALID:
        lo_d, hi_d = _date_param(params, "min", rt), _date_param(params, "max", rt)
        order = str(params.get("textOrder", "DMY"))
        if order not in ("DMY", "MDY", "YMD"):
            raise RuleConfigError(rt, "textOrder")
        return {"min": lo_d, "max": hi_d, "textOrder": order}
    if rule_type is ValidationRuleType.PHONE:
        lo = _int_param(params, "minDigits", rt, 3, 20) or 7
        hi = _int_param(params, "maxDigits", rt, 3, 20) or 15
        if hi < lo:
            raise RuleConfigError(rt, "maxDigits")
        return {"minDigits": lo, "maxDigits": hi, "allowPlus": bool(params.get("allowPlus", True))}
    if rule_type is ValidationRuleType.UNIQUE:
        return {
            "caseSensitive": bool(params.get("caseSensitive", False)),
            "normalizeArabic": bool(params.get("normalizeArabic", True)),
        }
    if rule_type is ValidationRuleType.ALLOWED_VALUES:
        values = params.get("values")
        if not isinstance(values, list) or not values or len(values) > MAX_LIST:
            raise RuleConfigError(rt, "values")
        clean = [str(v).strip() for v in values if str(v).strip()]
        if not clean:
            raise RuleConfigError(rt, "values")
        return {"values": clean, "caseSensitive": bool(params.get("caseSensitive", False))}
    if rule_type is ValidationRuleType.REGEX:
        pattern = str(params.get("pattern", ""))
        if not pattern or len(pattern) > MAX_PATTERN:
            raise RuleConfigError(rt, "pattern")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise RuleConfigError(rt, "pattern") from exc
        return {"pattern": pattern, "mustMatch": bool(params.get("mustMatch", True))}
    if rule_type is ValidationRuleType.CUSTOM_COLUMN:
        condition = str(params.get("condition", ""))
        if condition not in _CONDITIONS:
            raise RuleConfigError(rt, "condition")
        value = str(params.get("value", ""))
        if len(value) > 200 or (condition in ("gt", "gte", "lt", "lte") and _NUMBER.match(value) is None):
            raise RuleConfigError(rt, "value")
        return {"condition": condition, "value": value}
    if rule_type is ValidationRuleType.CROSS_FIELD:
        op = str(params.get("op", ""))
        if op not in _COMPARE_OPS:
            raise RuleConfigError(rt, "op")
        other = _int_param(params, "otherCol", rt, 1, 16_384)
        other_field = str(params.get("otherFieldId") or "") or None
        if (other is None) == (other_field is None):  # exactly one way to name the other column
            raise RuleConfigError(rt, "otherCol")
        return {"op": op, "otherCol": other, "otherFieldId": other_field}
    if rule_type is ValidationRuleType.INVISIBLE_CHARS:
        return {"includeNbsp": bool(params.get("includeNbsp", True))}
    return {}


# ---------------------------------------------------------------------------------------- checks
def check_cell(
    rule_type: ValidationRuleType, params: dict[str, Any], cell: CellValue | None
) -> IssueHit | None:
    """``None`` = passed. Blank cells only fail ``required`` / ``empty_cell`` (the other rules say
    nothing about missing values; that is what ``required`` is for)."""
    blank = is_blank(cell)
    if rule_type is ValidationRuleType.REQUIRED:
        return IssueHit("validation.issue.required") if blank else None
    if rule_type is ValidationRuleType.EMPTY_CELL:
        return IssueHit("validation.issue.emptyCell") if blank else None
    if blank:
        return None
    text = cell_text(cell)
    c = effective(cell)
    if rule_type is ValidationRuleType.TEXT_LENGTH:
        n = len(text.strip())
        if params.get("min") is not None and n < params["min"]:
            return IssueHit("validation.issue.textTooShort", {"length": n, "min": params["min"]})
        if params.get("max") is not None and n > params["max"]:
            return IssueHit("validation.issue.textTooLong", {"length": n, "max": params["max"]})
        return None
    if rule_type is ValidationRuleType.WORD_COUNT:
        n = len(_words(text))
        if params.get("min") is not None and n < params["min"]:
            return IssueHit("validation.issue.tooFewWords", {"count": n, "min": params["min"]})
        if params.get("max") is not None and n > params["max"]:
            return IssueHit("validation.issue.tooManyWords", {"count": n, "max": params["max"]})
        return None
    if rule_type is ValidationRuleType.NAME_COMPLETENESS:
        # Invisible format characters (ZWSP, bidi marks) are the invisible_chars rule's finding,
        # not "symbols" in the name: judge the name as the reader sees it.
        text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
        if not params.get("allowDigits") and _NAME_DIGIT.search(text.translate(_DIGITS)):
            return IssueHit("validation.issue.nameHasDigits")
        if not _NAME_ALLOWED.match(text):
            return IssueHit("validation.issue.nameHasSymbols")
        parts = name_parts(text, params.get("compoundPrefixes", ()), params.get("compoundSuffixes", ()))
        if len(parts) < params.get("minParts", 4):
            return IssueHit(
                "validation.issue.nameIncomplete", {"parts": len(parts), "min": params.get("minParts", 4)}
            )
        if params.get("maxParts") is not None and len(parts) > params["maxParts"]:
            return IssueHit("validation.issue.nameTooLong", {"parts": len(parts), "max": params["maxParts"]})
        return None
    if rule_type is ValidationRuleType.NUMERIC_RANGE:
        value = _number(cell)
        if value is None:
            return IssueHit("validation.issue.notNumber")
        if params.get("integer") and value != value.to_integral_value():
            return IssueHit("validation.issue.notInteger")
        if params.get("min") is not None and value < Decimal(params["min"]):
            return IssueHit("validation.issue.belowMin", {"min": params["min"]})
        if params.get("max") is not None and value > Decimal(params["max"]):
            return IssueHit("validation.issue.aboveMax", {"max": params["max"]})
        if c is not None and c.t == "s":
            return IssueHit(
                "validation.issue.numberAsText", suggestion=CellValue("n", c.raw.strip().translate(_DIGITS))
            )
        return None
    if rule_type is ValidationRuleType.DATE_VALID:
        if c is not None and c.t == "d":
            iso = c.raw[:10]
            if params.get("min") and iso < params["min"]:
                return IssueHit("validation.issue.dateBeforeMin", {"min": params["min"]})
            if params.get("max") and iso > params["max"]:
                return IssueHit("validation.issue.dateAfterMax", {"max": params["max"]})
            return None
        parsed = parse_date_text(text, str(params.get("textOrder", "DMY")))
        if parsed is not None:
            return IssueHit("validation.issue.dateAsText", suggestion=CellValue("d", parsed.isoformat()))
        if c is not None and c.t == "n":
            return IssueHit("validation.issue.numberNotDate")
        return IssueHit("validation.issue.invalidDate")
    if rule_type is ValidationRuleType.EMAIL:
        trimmed = text.strip()
        if _EMAIL.match(trimmed):
            return (
                IssueHit("validation.issue.emailSpaces", suggestion=CellValue("s", trimmed))
                if trimmed != text
                else None
            )
        return IssueHit("validation.issue.invalidEmail")
    if rule_type is ValidationRuleType.PHONE:
        compact = _PHONE_SEPARATORS.sub("", text.translate(_DIGITS))
        plus = compact.startswith("+")
        digits = compact[1:] if plus else compact
        if (plus and not params.get("allowPlus", True)) or not digits.isdigit():
            return IssueHit("validation.issue.invalidPhone")
        if not params.get("minDigits", 7) <= len(digits) <= params.get("maxDigits", 15):
            return IssueHit(
                "validation.issue.phoneLength",
                {
                    "digits": len(digits),
                    "min": params.get("minDigits", 7),
                    "max": params.get("maxDigits", 15),
                },
            )
        if c is not None and c.t == "n":
            return IssueHit("validation.issue.phoneAsNumber")
        return None
    if rule_type is ValidationRuleType.ALLOWED_VALUES:
        case = bool(params.get("caseSensitive", False))
        allowed = params.get("values", [])
        if any(_fold(text, case, arabic=False) == _fold(v, case, arabic=False) for v in allowed):
            return None
        near = next(
            (v for v in allowed if _fold(text, False, arabic=True) == _fold(v, False, arabic=True)), None
        )
        return IssueHit(
            "validation.issue.notAllowed",
            {"allowed": ", ".join(allowed[:10])},
            suggestion=CellValue("s", near) if near is not None else None,
        )
    if rule_type is ValidationRuleType.REGEX:
        matched = re.search(str(params["pattern"]), text) is not None
        if matched != bool(params.get("mustMatch", True)):
            return IssueHit(
                "validation.issue.regex"
                if params.get("mustMatch", True)
                else "validation.issue.regexForbidden"
            )
        return None
    if rule_type is ValidationRuleType.CUSTOM_COLUMN:
        return (
            None
            if condition_holds(str(params["condition"]), str(params.get("value", "")), cell)
            else IssueHit(
                "validation.issue.custom",
                {"condition": params["condition"], "value": params.get("value", "")},
            )
        )
    if rule_type is ValidationRuleType.NUMERIC_PRECISION:
        if c is not None and c.t == "n":
            raw = c.raw.strip()
            if "e" in raw.lower() and abs(Decimal(raw)) >= Decimal(10) ** MAX_SIGNIFICANT_DIGITS:
                return IssueHit("validation.issue.precisionLost")
            digits = raw.lstrip("-").split(".")[0].lstrip("0")
            if len(digits) > MAX_SIGNIFICANT_DIGITS:
                return IssueHit("validation.issue.precisionLost")
        return None
    if rule_type is ValidationRuleType.INVISIBLE_CHARS:
        if c is None or c.t != "s":
            return None
        found = invisible_characters(c.raw)
        if not params.get("includeNbsp", True):
            found = [f for f in found if f[1] != "NO-BREAK SPACE"]
        if not found:
            return None
        names = sorted({name for _i, name in found})
        return IssueHit("validation.issue.invisibleChars", {"names": ", ".join(names), "count": len(found)})
    return None


def condition_holds(condition: str, value: str, cell: CellValue | None) -> bool:
    text = cell_text(cell)
    if condition == "blank":
        return is_blank(cell)
    if condition == "notBlank":
        return not is_blank(cell)
    folded, target = text.casefold(), value.casefold()
    if condition == "equals":
        return folded.strip() == target.strip()
    if condition == "notEqual":
        return folded.strip() != target.strip()
    if condition == "contains":
        return target in folded
    if condition == "notContains":
        return target not in folded
    if condition == "startsWith":
        return folded.startswith(target)
    if condition == "endsWith":
        return folded.endswith(target)
    number = _number(cell)
    if number is None:
        return False
    limit = Decimal(value)
    return {"gt": number > limit, "gte": number >= limit, "lt": number < limit, "lte": number <= limit}[
        condition
    ]


def _comparable(cell: CellValue | None) -> Decimal | str:
    number = _number(cell)
    if number is not None:
        return number
    c = effective(cell)
    if c is not None and c.t == "d":
        return c.raw
    return " ".join(cell_text(cell).split()).casefold()


def check_cross(op: str, cell: CellValue | None, other: CellValue | None, other_ref: str) -> IssueHit | None:
    if op == "requiredIf":
        return (
            IssueHit("validation.issue.requiredIf", {"other": other_ref})
            if is_blank(cell) and not is_blank(other)
            else None
        )
    if op == "emptyIf":
        return (
            IssueHit("validation.issue.emptyIf", {"other": other_ref})
            if not is_blank(cell) and not is_blank(other)
            else None
        )
    if is_blank(cell) or is_blank(other):
        return None
    a, b = _comparable(cell), _comparable(other)
    if type(a) is not type(b):
        a, b = str(a), str(b)
    ok = {
        "eq": a == b,
        "ne": a != b,
        "lt": a < b,  # type: ignore[operator]
        "lte": a <= b,  # type: ignore[operator]
        "gt": a > b,  # type: ignore[operator]
        "gte": a >= b,  # type: ignore[operator]
    }[op]
    return None if ok else IssueHit("validation.issue.crossField", {"op": op, "other": other_ref})


class UniqueTracker[K]:
    """Collects the values of one column; ``duplicates()`` yields every occurrence of a value that
    appears more than once, with the other rows that hold it."""

    def __init__(self, params: dict[str, Any]) -> None:
        self._case = bool(params.get("caseSensitive", False))
        self._arabic = bool(params.get("normalizeArabic", True))
        self._seen: dict[str, list[tuple[int, K]]] = {}

    def add(self, row: int, key: K, cell: CellValue | None) -> None:
        if is_blank(cell):
            return
        self._seen.setdefault(_fold(cell_text(cell), self._case, self._arabic), []).append((row, key))

    def duplicates(self) -> Iterable[tuple[K, IssueHit]]:
        for occurrences in self._seen.values():
            if len(occurrences) > 1:
                rows = sorted(r for r, _k in occurrences)
                for row, key in occurrences:
                    others = [r for r in rows if r != row][:5]
                    yield (
                        key,
                        IssueHit(
                            "validation.issue.duplicate",
                            {"count": len(occurrences), "rows": ", ".join(str(r) for r in others)},
                        ),
                    )
