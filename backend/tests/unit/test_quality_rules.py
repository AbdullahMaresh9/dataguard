"""Cleaning and validation rules (FR-04, FR-05; TESTING_STRATEGY.md §3 properties; AC-03..AC-06)."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.rules.cleaning import (
    CLEANING_DEFAULT_ORDER,
    CleaningConfigError,
    CleaningContext,
    CleaningRuleType,
    CleaningStep,
    check_params,
    clean_value,
    default_chain,
    describe_invisible,
    order_steps,
    value_hash,
)
from app.domain.rules.validation import (
    DEFAULT_COMPOUND_PREFIXES,
    DEFAULT_COMPOUND_SUFFIXES,
    RuleConfigError,
    UniqueTracker,
    ValidationRuleType,
    check_cell,
    check_cross,
    name_parts,
)
from app.domain.rules.validation import (
    check_params as vparams,
)
from app.domain.value_objects.cell import CellValue

R = CleaningRuleType
V = ValidationRuleType


def s(text: str) -> CellValue:
    return CellValue("s", text)


def clean(text: str, *rules: R, ctx: CleaningContext | None = None, **params: Any) -> CellValue | None:
    steps = order_steps([CleaningStep(r, check_params(r, params)) for r in rules])
    result = clean_value(s(text), steps, ctx or CleaningContext())
    return None if result is None else result.proposed


def check(rule: V, cell: CellValue | None, **params: Any) -> str | None:
    hit = check_cell(rule, vparams(rule, params), cell)
    return None if hit is None else hit.key


# ------------------------------------------------------------------ cleaning: whitespace (AC-05)
def test_ac05_spaces_collapse_and_trim() -> None:
    assert clean("  فاطمة   عبد الله  ", R.TRIM, R.COLLAPSE_SPACES) == s("فاطمة عبد الله")
    assert clean("a\u00a0b", R.NBSP) == s("a b")
    assert clean("نص نظيف", *CLEANING_DEFAULT_ORDER[:0], R.TRIM) is None  # nothing to change


def test_line_breaks_are_kept_and_each_line_trimmed() -> None:
    assert clean("سطر  أول  \n   سطر ثان ", R.TRIM, R.COLLAPSE_SPACES) == s("سطر أول\nسطر ثان")


def test_only_invisible_or_spaces_becomes_empty() -> None:
    assert clean(" \u200b ", R.TRIM, R.INVISIBLE_CHARS) == CellValue("z")


def test_invisible_and_bidi_are_named() -> None:
    names = [d["name"] for d in describe_invisible("a\u200bb\u200fc\ufeff")]
    assert names == ["ZERO WIDTH SPACE", "RIGHT-TO-LEFT MARK", "ZERO WIDTH NO-BREAK SPACE"]
    assert describe_invisible("a\u200bb")[0] == {
        "index": 1,
        "codepoint": "U+200B",
        "name": "ZERO WIDTH SPACE",
    }
    assert clean("x\u200fy", R.BIDI_MARKS) == s("xy")
    # joiners are kept unless asked: they shape Persian/Arabic words
    assert clean("a\u200cb", R.INVISIBLE_CHARS) is None
    assert clean("a\u200cb", R.INVISIBLE_CHARS, includeJoiners=True) == s("ab")


# ------------------------------------------------------------------ cleaning: Arabic (AC-06)
def test_ac06_alef_is_only_a_chosen_suggestion() -> None:
    assert clean("أحمد إبراهيم آمنة", R.ALEF_NORMALIZE) == s("احمد ابراهيم امنة")
    assert clean("أحمد", *[r for r in R if r not in (R.ALEF_NORMALIZE, R.CUSTOM_REGEX_REPLACE)]) is None
    for step in default_chain():  # the safe default chain never touches letters
        assert step.rule_type not in (R.ALEF_NORMALIZE, R.TAA_MARBUTA, R.ALEF_MAQSURA, R.HAMZA_CARRIERS)


def test_other_arabic_rules() -> None:
    assert clean("مـحـمـد", R.TATWEEL) == s("محمد")
    assert clean("فاطمة", R.TAA_MARBUTA) == s("فاطمه")
    assert clean("مصطفى", R.ALEF_MAQSURA) == s("مصطفي")
    assert clean("مُحَمَّد", R.DIACRITICS) == s("محمد")
    assert clean("١٢٣", R.ARABIC_DIGITS) == s("123")
    assert clean("\ufefb", R.PRESENTATION_FORMS) == s("\u0644\u0627")


def test_nfc_recomposition_alone_is_not_a_change() -> None:
    assert clean("\u0627\u0653", R.TRIM) is None  # decomposed alef-madda stays as typed


# ------------------------------------------------------------------ cleaning: numbers and dates
def test_numeric_text_keeps_identifiers_and_precision() -> None:
    assert clean("12", R.NUMERIC_TEXT) == CellValue("n", "12")
    assert clean("0123", R.NUMERIC_TEXT) is None  # leading zero = identifier
    assert clean("1234567890123456", R.NUMERIC_TEXT) is None  # > 15 digits stays text
    assert clean("1,250", R.NUMERIC_TEXT) is None
    assert clean("1,250", R.NUMERIC_TEXT, allowThousands=True) == CellValue("n", "1250")
    assert clean("55", R.NUMERIC_TEXT, ctx=CleaningContext(inferred_type="phone")) is None
    assert clean("55", R.NUMERIC_TEXT, ctx=CleaningContext(file_format="csv")) is None  # CSV is text


def test_dates_never_guess_two_digit_years() -> None:
    assert clean("31/12/2020", R.DATE_FORMAT) == s("2020-12-31")
    assert clean("31/12/2020", R.DATE_FORMAT, output="date") == CellValue("d", "2020-12-31")
    assert clean("12/31/2020", R.DATE_FORMAT, inputOrder="MDY") == s("2020-12-31")
    assert clean("31/12/20", R.DATE_FORMAT) is None
    assert clean("31/02/2020", R.DATE_FORMAT) is None


def test_custom_regex_and_bad_params() -> None:
    assert clean("ID-77", R.CUSTOM_REGEX_REPLACE, pattern=r"^ID-", replacement="") == s("77")
    for params in ({"pattern": "("}, {"pattern": ""}, {"pattern": "a", "replacement": r"\9"}):
        with pytest.raises(CleaningConfigError):
            check_params(R.CUSTOM_REGEX_REPLACE, params)
    with pytest.raises(CleaningConfigError):
        check_params(R.DATE_FORMAT, {"inputOrder": "XYZ"})


def test_only_text_cells_are_cleaned() -> None:
    steps = default_chain()
    for cell in (CellValue("n", "1"), CellValue("f", "", formula=" A1 "), CellValue("b", "1"), None):
        assert clean_value(cell, steps) is None


def test_order_steps_is_canonical_and_unique() -> None:
    steps = order_steps([CleaningStep(R.TRIM), CleaningStep(R.TATWEEL), CleaningStep(R.TRIM, {"x": 1})])
    assert [st_.rule_type for st_ in steps] == [R.TATWEEL, R.TRIM] and steps[1].params == {}


def test_value_hash_ignores_style() -> None:
    assert value_hash(CellValue("s", "a", style=3)) == value_hash(s("a"))
    assert value_hash(None) == value_hash(CellValue("z")) != value_hash(s(""))
    assert value_hash(CellValue("n", "1")) != value_hash(s("1"))


# ------------------------------------------------------------------ cleaning: properties (§3)
_text = st.text(
    alphabet=st.sampled_from(list("ابتثجأإآةىي ـًٌٍَُِّ \u00a0\u200b\u200c\u200f\t\n" + "0123\u0664\u0665abc,./-")),
    max_size=40,
)
_rules = st.lists(st.sampled_from([r for r in R if r is not R.CUSTOM_REGEX_REPLACE]), unique=True, max_size=8)


@settings(max_examples=300, deadline=None)
@given(_text, _rules)
def test_property_cleaning_is_idempotent(text: str, rules: list[R]) -> None:
    steps = order_steps([CleaningStep(r, check_params(r, {})) for r in rules])
    first = clean_value(s(text), steps)
    if first is None:
        return
    second = clean_value(first.proposed, steps)
    assert second is None, (text, first.proposed, second)


@settings(max_examples=200, deadline=None)
@given(_text)
def test_property_no_rules_no_change(text: str) -> None:
    assert clean_value(s(text), []) is None


@settings(max_examples=200, deadline=None)
@given(_text)
def test_property_collapse_keeps_line_breaks(text: str) -> None:
    out = clean(text, R.COLLAPSE_SPACES, R.TRIM)
    result = text.strip() if out is None else out.raw
    assert result.count("\n") == text.strip().count("\n") or out == CellValue("z")


@settings(max_examples=200, deadline=None)
@given(_text, _rules)
def test_property_rule_without_targets_in_text_is_noop(text: str, rules: list[R]) -> None:
    """A letter rule only touches its letters: without hamza-alef forms ALEF_NORMALIZE changes
    nothing, so the chain gives the same result with or without it (FR-04: no blind corrections)."""
    plain = "".join(ch for ch in text if ch not in "\u0623\u0625\u0622\u0671")
    base = [r for r in rules if r is not R.ALEF_NORMALIZE]
    without = clean_value(s(plain), order_steps([CleaningStep(r, check_params(r, {})) for r in base]))
    with_alef = clean_value(
        s(plain), order_steps([CleaningStep(r, check_params(r, {})) for r in [*base, R.ALEF_NORMALIZE]])
    )
    assert (without.proposed if without else None) == (with_alef.proposed if with_alef else None)


# ------------------------------------------------------------------ validation: AC-03 / AC-04
def test_ac03_required_and_empty() -> None:
    for cell in (None, CellValue("z"), s(""), s("   "), s("\n")):
        assert check(V.REQUIRED, cell) == "validation.issue.required"
        assert check(V.EMPTY_CELL, cell) == "validation.issue.emptyCell"
    assert check(V.REQUIRED, s("x")) is None and check(V.REQUIRED, CellValue("n", "0")) is None
    assert check(V.REQUIRED, CellValue("f", "", formula="A1", cached=CellValue("s", ""))) is not None


def test_ac04_name_completeness_with_compound_parts() -> None:
    pre, suf = DEFAULT_COMPOUND_PREFIXES, DEFAULT_COMPOUND_SUFFIXES
    assert name_parts("عبد الرحمن محمد علي", pre, suf) == ["عبد الرحمن", "محمد", "علي"]
    assert name_parts("أبو بكر صالح سالم ناصر", pre, suf)[0] == "أبو بكر"
    assert name_parts("محمد نور الدين صالح", pre, suf) == ["محمد", "نور الدين", "صالح"]
    assert check(V.NAME_COMPLETENESS, s("عبد الرحمن محمد علي")) == "validation.issue.nameIncomplete"
    assert check(V.NAME_COMPLETENESS, s("عبد الرحمن محمد علي حسن")) is None
    assert check(V.NAME_COMPLETENESS, s("خالد أحمد"), minParts=2) is None
    assert check(V.NAME_COMPLETENESS, s("محمد 2 علي حسن")) == "validation.issue.nameHasDigits"
    assert check(V.NAME_COMPLETENESS, s("محمد @ علي حسن")) == "validation.issue.nameHasSymbols"
    assert check(V.NAME_COMPLETENESS, s("أ ب ج د هـ"), maxParts=4) == "validation.issue.nameTooLong"
    assert check(V.NAME_COMPLETENESS, None) is None  # blanks are the business of "required"
    # an invisible ZWSP / RLM is the invisible_chars rule's finding, not a "symbol" in the name
    assert check(V.NAME_COMPLETENESS, s("خالد\u200b أحمد")) == "validation.issue.nameIncomplete"
    assert check(V.NAME_COMPLETENESS, s("\u200fمحمد علي صالح حسن")) is None


def test_text_rules() -> None:
    assert check(V.TEXT_LENGTH, s("ab"), min=3) == "validation.issue.textTooShort"
    assert check(V.TEXT_LENGTH, s("abcd"), max=3) == "validation.issue.textTooLong"
    assert check(V.WORD_COUNT, s("a b"), min=3) == "validation.issue.tooFewWords"
    assert check(V.REGEX, s("A12"), pattern=r"^\d+$") == "validation.issue.regex"
    assert check(V.REGEX, s("x--y"), pattern="--", mustMatch=False) == "validation.issue.regexForbidden"
    assert check(V.ALLOWED_VALUES, s("الطب"), values=["الطب", "الحاسوب"]) is None
    hit = check_cell(V.ALLOWED_VALUES, vparams(V.ALLOWED_VALUES, {"values": ["إدارة"]}), s("اداره"))
    assert hit is not None and hit.suggestion == s("إدارة")  # near match is suggested, not applied
    assert check(V.CUSTOM_COLUMN, s("abc"), condition="startsWith", value="x") == "validation.issue.custom"
    assert check(V.CUSTOM_COLUMN, CellValue("n", "5"), condition="gt", value="3") is None


def test_numbers_dates_contacts() -> None:
    assert check(V.NUMERIC_RANGE, s("abc")) == "validation.issue.notNumber"
    assert check(V.NUMERIC_RANGE, CellValue("n", "230"), max=100) == "validation.issue.aboveMax"
    assert check(V.NUMERIC_RANGE, CellValue("n", "2.5"), integer=True) == "validation.issue.notInteger"
    hit = check_cell(V.NUMERIC_RANGE, vparams(V.NUMERIC_RANGE, {}), s("١٩"))
    assert (
        hit is not None
        and hit.key == "validation.issue.numberAsText"
        and hit.suggestion == CellValue("n", "19")
    )
    assert check(V.DATE_VALID, CellValue("d", "2024-01-01")) is None
    assert (
        check(V.DATE_VALID, CellValue("d", "2019-01-01"), min="2020-01-01")
        == "validation.issue.dateBeforeMin"
    )
    assert check(V.DATE_VALID, s("31/12/2020")) == "validation.issue.dateAsText"
    assert check(V.DATE_VALID, s("31/13/2020")) == "validation.issue.invalidDate"
    assert check(V.DATE_VALID, CellValue("n", "45000")) == "validation.issue.numberNotDate"
    assert check(V.EMAIL, s("a@b.co")) is None and check(V.EMAIL, s("a@b")) == "validation.issue.invalidEmail"
    assert check(V.PHONE, s("+967 777-123-456")) is None
    assert check(V.PHONE, s("12")) == "validation.issue.phoneLength"
    assert check(V.PHONE, s("077x")) == "validation.issue.invalidPhone"
    assert check(V.PHONE, CellValue("n", "771234567")) == "validation.issue.phoneAsNumber"  # zero lost


def test_precision_and_invisible() -> None:
    assert (
        check(V.NUMERIC_PRECISION, CellValue("n", "1234567890123456789")) == "validation.issue.precisionLost"
    )
    assert (
        check(V.NUMERIC_PRECISION, CellValue("n", "1.23456789012346E+19")) == "validation.issue.precisionLost"
    )
    assert check(V.NUMERIC_PRECISION, CellValue("n", "123456789012345")) is None
    assert check(V.INVISIBLE_CHARS, s("a\u200bb")) == "validation.issue.invisibleChars"
    assert check(V.INVISIBLE_CHARS, s("a\u00a0b"), includeNbsp=False) is None


def test_cross_field_and_unique() -> None:
    assert check_cross("lte", CellValue("n", "5"), CellValue("n", "3"), "C2") is not None
    assert check_cross("lte", CellValue("d", "2020-01-01"), CellValue("d", "2021-01-01"), "C2") is None
    assert check_cross("requiredIf", None, s("x"), "C2") is not None
    assert check_cross("eq", None, s("x"), "C2") is None  # blanks are skipped
    tracker: UniqueTracker[str] = UniqueTracker({"normalizeArabic": True})
    for row, value in ((2, "أحمد"), (3, "احمد"), (4, "علي"), (5, "")):
        tracker.add(row, f"r{row}", s(value))
    dup = dict(tracker.duplicates())
    assert set(dup) == {"r2", "r3"} and dup["r2"].params == {"count": 2, "rows": "3"}


@pytest.mark.parametrize(
    ("rule", "params"),
    [
        (V.TEXT_LENGTH, {}),
        (V.TEXT_LENGTH, {"min": 5, "max": 2}),
        (V.NUMERIC_RANGE, {"min": "x"}),
        (V.DATE_VALID, {"min": "2020-13-01"}),
        (V.ALLOWED_VALUES, {"values": []}),
        (V.REGEX, {"pattern": "["}),
        (V.CROSS_FIELD, {"op": "lt"}),
        (V.CROSS_FIELD, {"op": "lt", "otherCol": 2, "otherFieldId": "f"}),
        (V.CUSTOM_COLUMN, {"condition": "gt", "value": "abc"}),
        (V.NAME_COMPLETENESS, {"minParts": 0}),
    ],
)
def test_bad_validation_params(rule: V, params: dict[str, Any]) -> None:
    with pytest.raises(RuleConfigError):
        vparams(rule, params)
