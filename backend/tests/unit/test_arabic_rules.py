"""ADR-019 Arabic normalisation: each rule independent; search folding uses the matching set."""

from __future__ import annotations

import pytest

from app.domain.rules.search import fold
from app.domain.rules.text.arabic import (
    MATCHING_DEFAULT,
    ArabicRule,
    invisible_characters,
    normalize_arabic,
)
from app.domain.rules.view import cell_matches, fts_query
from app.domain.value_objects.cell import CellValue

R = ArabicRule


@pytest.mark.parametrize(
    ("rule", "src", "out"),
    [
        (R.ALEF_NORMALIZE, "أحمد إبراهيم آمنة ٱلله", "احمد ابراهيم امنة الله"),
        (R.ALEF_MAQSURA, "مصطفى", "مصطفي"),
        (R.TAA_MARBUTA, "فاطمة", "فاطمه"),
        (R.HAMZA_CARRIERS, "مؤمن هيئة", "مومن هيية"),
        (R.TATWEEL, "محـــمد", "محمد"),
        (R.DIACRITICS, "مُحَمَّدٌ", "محمد"),
        (R.ARABIC_DIGITS, "٠١٢٣ ۴۵۶", "0123 456"),
        (R.PERSIAN_LETTERS, "کریم", "كريم"),
        (R.PRESENTATION_FORMS, "\ufefb\ufe8d", "\u0644\u0627\u0627"),
        (R.BIDI_MARKS, "\u200f123\u200e\u202b4\u2066", "1234"),
        (R.ZERO_WIDTH, "a\u200bb\ufeff", "ab"),
        (R.ZERO_WIDTH_JOINERS, "a\u200cb\u200d", "ab"),
    ],
)
def test_each_rule_alone(rule: ArabicRule, src: str, out: str) -> None:
    assert normalize_arabic(src, frozenset({rule})) == out


def test_rules_are_independent() -> None:
    text = "أحمدُ ـ ٣ ة"
    assert normalize_arabic(text, frozenset()) == text
    assert normalize_arabic(text, frozenset({R.DIACRITICS})) == "أحمد ـ ٣ ة"
    assert normalize_arabic(text, frozenset({R.ALEF_NORMALIZE})) == "احمدُ ـ ٣ ة"


def test_matching_defaults_follow_srs_table() -> None:
    assert R.TAA_MARBUTA not in MATCHING_DEFAULT and R.HAMZA_CARRIERS not in MATCHING_DEFAULT
    assert R.ZERO_WIDTH_JOINERS not in MATCHING_DEFAULT
    assert normalize_arabic("إِبْرَاهِيمُ مُصْطَفَى ١٢") == "ابراهيم مصطفي 12"
    assert normalize_arabic("فاطمة") == "فاطمة"  # taa marbuta is never folded by default


def test_decomposed_hamza_is_composed_first() -> None:
    assert normalize_arabic("\u0627\u0654\u062d\u0645\u062f", frozenset({R.ALEF_NORMALIZE})) == "احمد"


def test_search_folding_finds_variants() -> None:
    assert fold("  أحمـد   محمّد  ") == "احمد محمد"
    assert fold("ABC ١٢٣") == "abc 123"
    hit = CellValue("s", "إبراهيم خالد")
    assert cell_matches(hit, "ابراهيم") and cell_matches(hit, "إبْراهيم")
    assert fts_query("أحمد ١٢") == '"احمد"* "12"*'


def test_invisible_characters_are_named() -> None:
    found = invisible_characters("a\u200fb\u00a0c\u200b")
    assert found == [(1, "RIGHT-TO-LEFT MARK"), (3, "NO-BREAK SPACE"), (5, "ZERO WIDTH SPACE")]
