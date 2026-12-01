"""Configurable matching: value preparation, the weighted score (ADR-020), classification, blocking
keys and candidate grouping (FR-06). Pure Python: similarities come from a ``MatchEngine`` port.

Score model (ADR-020) for a pair and the compared fields i (weight ``w_i >= 0``, similarity
``s_i`` in [0, 1]):

* present_i: both prepared values are non-empty.
* score    = 100 * sum(present) w_i s_i / (sum(present) w_i + sum(missing, penalize) w_i)
* coverage = sum(present) w_i / sum(all) w_i
* A field threshold turns a similarity below it into 0 ("disagrees").
* Exact needs every field present with similarity 1; any class >= Medium needs
  ``coverage >= minCoverage`` and every required field present, otherwise it drops to Low with
  ``INSUFFICIENT_EVIDENCE``. A ``conflict_if_different`` field present on both sides and different
  makes the pair Conflicting when the rest of the score is >= Medium, otherwise No Match.

Matching normalisation works on temporary copies (ADR-019): cell values are never changed.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from app.domain.rules.cleaning import parse_date_text
from app.domain.rules.text.arabic import MATCHING_DEFAULT, ArabicRule, normalize_arabic
from app.domain.rules.validation import cell_text, name_parts
from app.domain.value_objects.cell import CellValue

EPS = 1e-9


class Comparator(StrEnum):
    EXACT = "exact"  # identical text (surrounding spaces ignored)
    NORMALIZED_EXACT = "normalized_exact"  # identical after the field's normalisation
    RATIO = "ratio"  # character similarity (Levenshtein ratio)
    TOKEN_SORT = "token_sort"  # noqa: S105 - word order ignored
    TOKEN_SET = "token_set"  # noqa: S105 - extra words on one side ignored
    PARTIAL = "partial"  # best matching substring
    NUMERIC_TOLERANCE = "numeric_tolerance"  # |a - b| <= tolerance
    DATE_EQUAL = "date_equal"  # same calendar date (date cells, ISO or day-first text)
    IDENTIFIER = "identifier"  # letters and digits only, digits folded, optional leading zeros


FUZZY = frozenset({Comparator.RATIO, Comparator.TOKEN_SORT, Comparator.TOKEN_SET, Comparator.PARTIAL})
EQUALITY = frozenset(
    {Comparator.EXACT, Comparator.NORMALIZED_EXACT, Comparator.DATE_EQUAL, Comparator.IDENTIFIER}
)


class FieldRole(StrEnum):
    PRIMARY = "primary"  # key evidence; default blocking keys come from primary fields
    SECONDARY = "secondary"
    EXCLUDED = "excluded"  # shown side by side, never compared


class MissingPolicy(StrEnum):
    SKIP = "skip"
    PENALIZE = "penalize"


class ConflictPolicy(StrEnum):
    NONE = "none"
    CONFLICT_IF_DIFFERENT = "conflict_if_different"


class MatchClass(StrEnum):
    EXACT = "exact"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"
    CONFLICTING = "conflicting"


# Ordering for "never raises the classification" (conflicting sits with medium: a warning class).
CLASS_RANK: dict[MatchClass, int] = {
    MatchClass.NONE: 0,
    MatchClass.LOW: 1,
    MatchClass.MEDIUM: 2,
    MatchClass.CONFLICTING: 2,
    MatchClass.HIGH: 3,
    MatchClass.EXACT: 4,
}


class BlockMethod(StrEnum):
    EXACT = "exact"
    FIRST_TOKEN = "first_token"  # noqa: S105
    LAST_TOKEN = "last_token"  # noqa: S105
    PREFIX = "prefix"


class GroupType(StrEnum):
    PAIR = "pair"
    ONE_TO_MANY = "one_to_many"
    MANY_TO_ONE = "many_to_one"
    MANY_TO_MANY = "many_to_many"
    DUPLICATE_CLUSTER = "duplicate_cluster"


FLAG_INSUFFICIENT = "INSUFFICIENT_EVIDENCE"
FLAG_AMBIGUOUS = "AMBIGUOUS"
NAME_PREFIXES = ("عبد", "أبو", "ابو", "أم", "ام", "آل", "بن", "ابن", "بنت")
NAME_SUFFIXES = ("الدين", "الله")
MAX_FIELDS = 20
MAX_BLOCK_KEYS = 5


class MatchConfigError(ValueError):
    def __init__(self, message: str, params: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.params = params or {}


# ------------------------------------------------------------------------------- configuration
@dataclass(frozen=True, slots=True)
class Normalization:
    """Matching normalisation of a field (temporary copies only, ADR-019)."""

    arabic: bool = True  # SRS FR-04.04 "matching keys" rules: alef forms, yeh, diacritics, tatweel, ...
    taa_marbuta: bool = False  # also fold teh marbuta -> heh (riskier; off by default)
    casefold: bool = True
    digits: bool = True  # Arabic-Indic / Persian digits -> ASCII
    punctuation: bool = False  # punctuation and symbols -> space
    leading_zeros: bool = False  # identifier comparator: "007" == "7"

    def to_dict(self) -> dict[str, bool]:
        return {
            "arabic": self.arabic,
            "taaMarbuta": self.taa_marbuta,
            "casefold": self.casefold,
            "digits": self.digits,
            "punctuation": self.punctuation,
            "leadingZeros": self.leading_zeros,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> Normalization:
        d = data or {}
        base = cls()
        return cls(
            arabic=bool(d.get("arabic", base.arabic)),
            taa_marbuta=bool(d.get("taaMarbuta", base.taa_marbuta)),
            casefold=bool(d.get("casefold", base.casefold)),
            digits=bool(d.get("digits", base.digits)),
            punctuation=bool(d.get("punctuation", base.punctuation)),
            leading_zeros=bool(d.get("leadingZeros", base.leading_zeros)),
        )


@dataclass(frozen=True, slots=True)
class MatchField:
    """One compared column pair (a ``matching_rules`` row)."""

    source_col: int
    target_col: int
    comparator: Comparator
    weight: float = 1.0
    role: FieldRole = FieldRole.SECONDARY
    required: bool = False
    field_threshold: float | None = None  # 0..100; below it the similarity counts as 0
    normalization: Normalization = field(default_factory=Normalization)
    missing_policy: MissingPolicy | None = None  # None = the profile default
    conflict_policy: ConflictPolicy = ConflictPolicy.NONE
    tolerance: float = 0.0  # numeric_tolerance only
    id: str = ""

    @property
    def compared(self) -> bool:
        return self.role is not FieldRole.EXCLUDED


@dataclass(frozen=True, slots=True)
class Thresholds:
    high: float = 90.0
    medium: float = 75.0
    low: float = 60.0
    min_coverage: float = 0.6

    def to_dict(self) -> dict[str, float]:
        return {"high": self.high, "medium": self.medium, "low": self.low, "minCoverage": self.min_coverage}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> Thresholds:
        d = data or {}
        base = cls()
        return cls(
            high=float(d.get("high", base.high)),
            medium=float(d.get("medium", base.medium)),
            low=float(d.get("low", base.low)),
            min_coverage=float(d.get("minCoverage", base.min_coverage)),
        )


@dataclass(frozen=True, slots=True)
class BlockingKey:
    source_col: int  # refers to the compared field with this source column
    method: BlockMethod = BlockMethod.EXACT
    length: int = 3  # prefix only


@dataclass(frozen=True, slots=True)
class Blocking:
    keys: tuple[BlockingKey, ...] = ()
    max_block_size: int = 2_000  # records in one block (both sides); larger blocks are not compared
    window: int | None = None  # sorted-neighbourhood window used inside oversized blocks instead

    def to_dict(self) -> dict[str, Any]:
        return {
            "keys": [
                {"sourceCol": k.source_col, "method": k.method.value, "length": k.length} for k in self.keys
            ],
            "maxBlockSize": self.max_block_size,
            "window": self.window,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> Blocking:
        d = data or {}
        keys = tuple(
            BlockingKey(int(k["sourceCol"]), BlockMethod(k.get("method", "exact")), int(k.get("length", 3)))
            for k in d.get("keys", [])
        )
        window = d.get("window")
        return cls(keys, int(d.get("maxBlockSize", 2_000)), int(window) if window else None)


def check_config(
    fields: Sequence[MatchField], thresholds: Thresholds, blocking: Blocking, self_match: bool
) -> None:
    """Raise ``MatchConfigError`` for a profile that cannot run or would mislead."""
    if len(fields) > MAX_FIELDS:
        raise MatchConfigError("too many fields", {"field": "rules", "max": MAX_FIELDS})
    seen: set[int] = set()
    for f in fields:
        if f.source_col in seen:
            raise MatchConfigError("a source column is used twice", {"field": "rules", "col": f.source_col})
        seen.add(f.source_col)
        if not (1 <= f.source_col <= 16_384 and 1 <= f.target_col <= 16_384):
            raise MatchConfigError("column outside the sheet", {"field": "rules"})
        if not (math.isfinite(f.weight) and 0 <= f.weight <= 1_000):
            raise MatchConfigError("weight must be between 0 and 1000", {"field": "weight"})
        if f.field_threshold is not None and not 0 <= f.field_threshold <= 100:
            raise MatchConfigError("field threshold must be between 0 and 100", {"field": "fieldThreshold"})
        if not (math.isfinite(f.tolerance) and f.tolerance >= 0):
            raise MatchConfigError("tolerance must be >= 0", {"field": "tolerance"})
        if self_match and f.source_col != f.target_col:
            raise MatchConfigError("a self match compares a column with itself", {"field": "rules"})
    t = thresholds
    if not (0 <= t.low <= t.medium <= t.high <= 100):
        raise MatchConfigError(
            "thresholds must satisfy 0 <= low <= medium <= high <= 100", {"field": "thresholds"}
        )
    if not 0 <= t.min_coverage <= 1:
        raise MatchConfigError("minCoverage must be between 0 and 1", {"field": "thresholds"})
    if len(blocking.keys) > MAX_BLOCK_KEYS:
        raise MatchConfigError("too many blocking keys", {"field": "blocking", "max": MAX_BLOCK_KEYS})
    compared = {f.source_col for f in fields if f.compared}
    for k in blocking.keys:
        if k.source_col not in compared:
            raise MatchConfigError("a blocking key must use a compared field", {"field": "blocking"})
        if k.method is BlockMethod.PREFIX and not 1 <= k.length <= 20:
            raise MatchConfigError("prefix length must be 1..20", {"field": "blocking"})
    if not 2 <= blocking.max_block_size <= 100_000:
        raise MatchConfigError("maxBlockSize must be 2..100000", {"field": "blocking"})
    if blocking.window is not None and not 2 <= blocking.window <= 200:
        raise MatchConfigError("window must be 2..200", {"field": "blocking"})


def default_comparator(inferred_type: str | None) -> Comparator:
    """A sensible comparator for a column type (a suggestion only)."""
    return {
        "identifier": Comparator.IDENTIFIER,
        "phone": Comparator.IDENTIFIER,
        "email": Comparator.NORMALIZED_EXACT,
        "date": Comparator.DATE_EQUAL,
        "number": Comparator.NUMERIC_TOLERANCE,
        "bool": Comparator.EXACT,
    }.get(inferred_type or "", Comparator.TOKEN_SORT)


def suggested_role(kind: str) -> FieldRole:
    return FieldRole.PRIMARY if kind in ("identifier", "name") else FieldRole.SECONDARY


def suggested_conflict(kind: str) -> ConflictPolicy:
    """Only a person's own identifier is evidence against identity; phones are often shared."""
    return ConflictPolicy.CONFLICT_IF_DIFFERENT if kind == "identifier" else ConflictPolicy.NONE


_KIND_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("email", ("بريد", "ايميل", "email", "e-mail", "mail")),
    ("phone", ("هاتف", "جوال", "موبايل", "تلفون", "phone", "mobile", "tel")),
    ("date", ("تاريخ", "ميلاد", "date", "birth", "dob")),
    ("identifier", ("رقم", "هوية", "وطني", "قيد", "كود", "رمز", "id", "no", "number", "code", "national")),
    ("name", ("اسم", "name")),
)
_DIGITS_ONLY = re.compile(r"^[0-9]+$")


def field_kind(header: str | None, values: Iterable[str]) -> str:
    """What a column holds, for matching suggestions: the header's wording, checked against a
    sample of its (prepared) values. Values win when they clearly disagree with the header."""
    sample = [v for v in values if v][:300]
    words = normalize_text(header or "", Normalization(punctuation=True)).split()

    def mentions(key: str) -> bool:
        key = normalize_text(key, Normalization())
        if key.isascii() and len(key) < 4:  # "id", "no", "tel": whole words only
            return key in words
        return any(key in w for w in words)  # Arabic: "الاسم", "الهاتف" (with the article)

    hinted = next((kind for kind, keys in _KIND_HINTS if any(mentions(k) for k in keys)), None)
    if not sample:
        return hinted or "text"
    n = len(sample)
    dates = sum(1 for v in sample if _iso_date(None, v) is not None)
    digits = sum(1 for v in sample if _DIGITS_ONLY.match(v.replace(" ", "").replace("-", "").lstrip("+")))
    emails = sum(1 for v in sample if "@" in v and "." in v.split("@")[-1])
    if emails >= 0.8 * n:
        return "email"
    if dates >= 0.8 * n and (hinted in (None, "date") or digits < 0.8 * n):
        return "date"
    if digits >= 0.8 * n:
        return "phone" if hinted == "phone" else "identifier"
    codes = sum(1 for v in sample if " " not in v.strip() and v.replace("-", "").replace("/", "").isalnum())
    if hinted == "identifier" and codes >= 0.8 * n:
        return "identifier"  # alphanumeric codes such as "A12"
    if hinted in ("identifier", "phone", "date", "email"):
        return "text"  # the values contradict the header
    return hinted or "text"


def default_blocking(fields: Sequence[MatchField]) -> tuple[BlockingKey, ...]:
    """Blocking keys derived from the primary fields when the profile defines none."""
    keys: list[BlockingKey] = []
    for f in fields:
        if f.role is not FieldRole.PRIMARY:
            continue
        if f.comparator in EQUALITY or f.comparator is Comparator.NUMERIC_TOLERANCE:
            if f.comparator is not Comparator.NUMERIC_TOLERANCE or f.tolerance == 0:
                keys.append(BlockingKey(f.source_col, BlockMethod.EXACT))
        else:
            keys.append(BlockingKey(f.source_col, BlockMethod.FIRST_TOKEN))
            keys.append(BlockingKey(f.source_col, BlockMethod.LAST_TOKEN))
    return tuple(keys[:MAX_BLOCK_KEYS])


# ------------------------------------------------------------------------------- preparation
_PUNCT_CATEGORIES = ("P", "S")
_NUMBER = re.compile(r"^[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$")


def _strip_punctuation(text: str) -> str:
    return "".join(" " if unicodedata.category(ch)[0] in _PUNCT_CATEGORIES else ch for ch in text)


def normalize_text(text: str, n: Normalization) -> str:
    rules: set[ArabicRule] = set()
    if n.arabic:
        rules |= MATCHING_DEFAULT
        if n.taa_marbuta:
            rules.add(ArabicRule.TAA_MARBUTA)
    if n.digits:
        rules.add(ArabicRule.ARABIC_DIGITS)
    if not n.arabic:  # invisible marks never carry meaning for matching
        rules |= {ArabicRule.BIDI_MARKS, ArabicRule.ZERO_WIDTH}
    out = normalize_arabic(text, frozenset(rules))
    out = unicodedata.normalize("NFKC", out)
    if n.casefold:
        out = out.casefold()
    if n.punctuation:
        out = _strip_punctuation(out)
    return " ".join(out.split())


def _iso_date(cell: CellValue | None, text: str) -> str | None:
    base = cell.cached if cell is not None and cell.t == "f" else cell
    if base is not None and base.t == "d":
        m = _ISO_DATE.match(base.raw)
        if m:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = _ISO_DATE.match(text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    parsed = parse_date_text(text, "DMY")
    return parsed.isoformat() if parsed else None


def prepare(cell: CellValue | None, f: MatchField) -> str:
    """The comparable form of a cell for one field ("" = missing)."""
    text = cell_text(cell)
    if not text.strip():
        return ""
    if f.comparator is Comparator.EXACT:
        return text.strip()
    if f.comparator is Comparator.IDENTIFIER:
        folded = normalize_text(text, replace(f.normalization, casefold=True, punctuation=False))
        out = "".join(ch for ch in folded if ch.isalnum())
        if f.normalization.leading_zeros:
            out = out.lstrip("0") or ("0" if out else "")
        return out
    if f.comparator is Comparator.DATE_EQUAL:
        return _iso_date(cell, text.strip()) or normalize_text(text, f.normalization)
    if f.comparator is Comparator.NUMERIC_TOLERANCE:
        folded = normalize_text(text, replace(f.normalization, punctuation=False))
        return folded.replace(",", "").replace(" ", "")
    return normalize_text(text, f.normalization)


def parse_number(prepared: str) -> float | None:
    if not _NUMBER.match(prepared):
        return None
    value = float(prepared)
    return value if math.isfinite(value) else None


def numeric_similarity(a: str, b: str, tolerance: float) -> float:
    x, y = parse_number(a), parse_number(b)
    if x is None or y is None:
        return 1.0 if a == b else 0.0
    return 1.0 if abs(x - y) <= tolerance + EPS else 0.0


# ------------------------------------------------------------------------------- scoring
@dataclass(frozen=True, slots=True)
class FieldReason:
    source_col: int
    target_col: int
    comparator: str
    present: bool
    similarity: float | None  # 0..1 as compared (after the field threshold); None when missing
    raw_similarity: float | None  # 0..1 before the field threshold
    weight: float
    contribution: float  # points of the 0..100 score this field adds
    reason_key: str
    left: str = ""
    right: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "sourceCol": self.source_col,
            "targetCol": self.target_col,
            "comparator": self.comparator,
            "present": self.present,
            "similarity": None if self.similarity is None else round(self.similarity, 4),
            "rawSimilarity": None if self.raw_similarity is None else round(self.raw_similarity, 4),
            "weight": self.weight,
            "contribution": round(self.contribution, 2),
            "reasonKey": self.reason_key,
            "left": self.left,
            "right": self.right,
        }


@dataclass(frozen=True, slots=True)
class PairScore:
    score: float  # 0..100
    coverage: float  # 0..1
    classification: MatchClass
    flags: tuple[str, ...] = ()
    reasons: tuple[FieldReason, ...] = ()


def effective_similarity(f: MatchField, sim: float) -> float:
    if f.field_threshold is not None and sim * 100 < f.field_threshold - EPS:
        return 0.0
    return sim


def _ratio(num: float, den: float) -> float:
    return 100.0 * num / den if den > 0 else 0.0


def score_pair(
    fields: Sequence[MatchField],
    sims: Sequence[float | None],
    thresholds: Thresholds,
    default_missing: MissingPolicy,
    values: Sequence[tuple[str, str]] | None = None,
) -> PairScore:
    """ADR-020 score, coverage, classification and per-field explanation.

    ``sims[i]`` is the raw similarity of ``fields[i]`` (0..1) or ``None`` when a side is missing.
    Excluded fields must not be passed. Summation follows field order (the vectorised engine sums
    in the same order so both give the same floats)."""
    num = den = present_w = total_w = 0.0
    rest_num = rest_den = 0.0
    conflicts: list[int] = []
    required_missing = False
    all_one = True
    eff: list[float | None] = []
    for f, raw in zip(fields, sims, strict=True):
        total_w += f.weight
        if raw is None:
            eff.append(None)
            all_one = False
            if f.required:
                required_missing = True
            if (f.missing_policy or default_missing) is MissingPolicy.PENALIZE:
                den += f.weight
                rest_den += f.weight
            continue
        s = effective_similarity(f, raw)
        eff.append(s)
        num += f.weight * s
        den += f.weight
        present_w += f.weight
        if s < 1.0:
            all_one = False
        if f.conflict_policy is ConflictPolicy.CONFLICT_IF_DIFFERENT and raw < 1.0:
            conflicts.append(f.source_col)
        else:
            rest_num += f.weight * s
            rest_den += f.weight
    score = _ratio(num, den)
    coverage = present_w / total_w if total_w > 0 else 0.0
    flags: list[str] = []
    t = thresholds
    if conflicts:
        flags.extend(f"CONFLICT:{c}" for c in conflicts)
        cls = MatchClass.CONFLICTING if _ratio(rest_num, rest_den) >= t.medium - EPS else MatchClass.NONE
    elif all_one and present_w > 0 and coverage >= 1.0 - EPS and score >= 100.0 - EPS:
        cls = MatchClass.EXACT
    elif score >= t.high - EPS:
        cls = MatchClass.HIGH
    elif score >= t.medium - EPS:
        cls = MatchClass.MEDIUM
    elif score >= t.low - EPS:
        cls = MatchClass.LOW
    else:
        cls = MatchClass.NONE
    insufficient = coverage < t.min_coverage - EPS or required_missing
    if cls is MatchClass.CONFLICTING:
        if insufficient:  # a conflict stays a visible warning; it is never turned into a weak match
            flags.append(FLAG_INSUFFICIENT)
    elif CLASS_RANK[cls] >= CLASS_RANK[MatchClass.MEDIUM] and insufficient:
        cls = MatchClass.LOW
        flags.append(FLAG_INSUFFICIENT)
    reasons = tuple(
        _reason(f, raw, s, den, values[i] if values else ("", ""), default_missing)
        for i, (f, raw, s) in enumerate(zip(fields, sims, eff, strict=True))
    )
    return PairScore(score, coverage, cls, tuple(flags), reasons)


def _reason(
    f: MatchField,
    raw: float | None,
    s: float | None,
    den: float,
    value: tuple[str, str],
    default_missing: MissingPolicy,
) -> FieldReason:
    if raw is None or s is None:
        penal = (f.missing_policy or default_missing) is MissingPolicy.PENALIZE
        key = "missing_penalized" if penal else "missing_skipped"
        if f.required:
            key = "required_missing"
        return FieldReason(
            f.source_col, f.target_col, f.comparator.value, False, None, None, f.weight, 0.0, key, *value
        )
    if f.conflict_policy is ConflictPolicy.CONFLICT_IF_DIFFERENT and raw < 1.0:
        key = "conflict"
    elif s >= 1.0:
        key = "equal"
    elif s < raw:
        key = "below_threshold"
    elif s == 0.0:
        key = "different"
    else:
        key = "similar"
    contribution = 100.0 * f.weight * s / den if den > 0 else 0.0
    return FieldReason(
        f.source_col, f.target_col, f.comparator.value, True, s, raw, f.weight, contribution, key, *value
    )


# ------------------------------------------------------------------------------- blocking keys
def block_key(prepared: str, key: BlockingKey) -> str:
    """The blocking value of a prepared field value ("" = the record is not in any block)."""
    if not prepared:
        return ""
    if key.method is BlockMethod.EXACT:
        return prepared
    if key.method is BlockMethod.PREFIX:
        return prepared.replace(" ", "")[: key.length]
    parts = name_parts(prepared, NAME_PREFIXES, NAME_SUFFIXES)
    if not parts:
        return ""
    return parts[0] if key.method is BlockMethod.FIRST_TOKEN else parts[-1]


# ------------------------------------------------------------------------------- grouping
@dataclass(frozen=True, slots=True)
class PairGroup:
    members: tuple[int, ...]  # indexes into the candidate list
    group_type: GroupType


def group_pairs(pairs: Sequence[tuple[int, int]], self_match: bool) -> list[PairGroup]:
    """Connected components of the candidate graph (left record ids vs right record ids).

    Deterministic: groups ordered by their smallest candidate index. Never merges or decides
    anything, it only shows one-to-many / many-to-one ambiguity (FR-06.07)."""
    parent: dict[tuple[int, int], tuple[int, int]] = {}

    def find(x: tuple[int, int]) -> tuple[int, int]:
        root = x
        while parent.setdefault(root, root) != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    def node(side: int, rid: int) -> tuple[int, int]:
        return (0, rid) if self_match else (side, rid)

    for left, right in pairs:
        a, b = find(node(0, left)), find(node(1, right))
        if a != b:
            parent[max(a, b)] = min(a, b)
    members: dict[tuple[int, int], list[int]] = {}
    for idx, (left, _right) in enumerate(pairs):
        members.setdefault(find(node(0, left)), []).append(idx)
    groups: list[PairGroup] = []
    for idxs in sorted(members.values(), key=lambda m: m[0]):
        lefts = {pairs[i][0] for i in idxs}
        rights = {pairs[i][1] for i in idxs}
        if self_match:
            gtype = GroupType.DUPLICATE_CLUSTER
        elif len(lefts) == 1 and len(rights) == 1:
            gtype = GroupType.PAIR
        elif len(lefts) == 1:
            gtype = GroupType.ONE_TO_MANY
        elif len(rights) == 1:
            gtype = GroupType.MANY_TO_ONE
        else:
            gtype = GroupType.MANY_TO_MANY
        groups.append(PairGroup(tuple(idxs), gtype))
    return groups


class DuplicateKind(StrEnum):
    """What makes two records look like the same entity (FR-07.02), strongest first."""

    EXACT = "exact"  # every compared field equal and present
    BY_ID = "by_id"  # an identifier field present on both sides and equal
    PARTIAL = "partial"  # every field present on both sides is equal, some are missing
    FUZZY = "fuzzy"  # similar, not equal


def duplicate_kind(
    classification: MatchClass, score: float, reasons: Sequence[Mapping[str, Any]]
) -> DuplicateKind:
    """Classifies a stored candidate from its classification, score and per-field reasons."""
    if classification is MatchClass.EXACT:
        return DuplicateKind.EXACT
    for r in reasons:
        if (
            r.get("comparator") == Comparator.IDENTIFIER.value
            and r.get("present")
            and (r.get("similarity") or 0) >= 1
        ):
            return DuplicateKind.BY_ID
    if score >= 100 and any(not r.get("present") for r in reasons):
        return DuplicateKind.PARTIAL
    return DuplicateKind.FUZZY


COHESION_OK = "ok"
COHESION_LOW = "low_cohesion"
COHESION_MAX_RECORDS = 200  # larger clusters are flagged without the all-pairs check


def cohesion_flag(min_internal_score: float | None, records: int, thresholds: Thresholds) -> str | None:
    """A cluster of three or more records is cohesive when *every* pair inside it scores at least
    Medium, not only the chain of candidates that joined it (A~B, B~C but A!~C is low)."""
    if records < 3:
        return None
    if min_internal_score is None or records > COHESION_MAX_RECORDS:
        return COHESION_LOW
    return COHESION_OK if min_internal_score >= thresholds.medium else COHESION_LOW


def group_class(classes: Iterable[MatchClass]) -> MatchClass:
    """The group shows its strongest candidate; a conflict anywhere makes it conflicting."""
    items = list(classes)
    if MatchClass.CONFLICTING in items:
        return MatchClass.CONFLICTING
    return max(items, key=lambda c: CLASS_RANK[c], default=MatchClass.NONE)
