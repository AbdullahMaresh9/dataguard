"""Arabic normalisation rules (ADR-019, SRS FR-04.04). Pure and dependency-free.

Each rule is independent and can be switched on alone. Normalisation is only ever applied to
*derived* text (search index, matching keys, comparisons); it never changes cell data. Cleaning
(Phase 5) turns the same rules into proposals that need approval.
"""

from __future__ import annotations

import re
import unicodedata
from enum import StrEnum


class ArabicRule(StrEnum):
    ALEF_NORMALIZE = "alef_normalize"  # alef with hamza above/below, madda, wasla -> bare alef (U+0627)
    ALEF_MAQSURA = "alef_maqsura"  # alef maqsura (U+0649) -> yeh (U+064A)
    TAA_MARBUTA = "taa_marbuta"  # teh marbuta (U+0629) -> heh (U+0647)
    HAMZA_CARRIERS = "hamza_carriers"  # waw/yeh with hamza (U+0624/U+0626) -> waw/yeh
    TATWEEL = "tatweel"  # remove tatweel (U+0640)
    DIACRITICS = "diacritics"  # remove harakat / tanween / shadda / sukun / Quranic marks
    ARABIC_DIGITS = "arabic_digits"  # Arabic-Indic and Persian digits (U+0660.., U+06F0..) -> ASCII
    PERSIAN_LETTERS = "persian_letters"  # keheh (U+06A9) -> kaf, Farsi yeh (U+06CC) -> yeh
    PRESENTATION_FORMS = "presentation_forms"  # U+FB50-FDFF, U+FE70-FEFF -> base letters
    BIDI_MARKS = "bidi_marks"  # remove LRM/RLM/embeddings/isolates
    ZERO_WIDTH = "zero_width"  # remove ZWSP / BOM (ZWNJ/ZWJ only with ZERO_WIDTH_JOINERS)
    ZERO_WIDTH_JOINERS = "zero_width_joiners"  # remove U+200C / U+200D


# SRS FR-04.04 table, "matching keys" column (also used for search).
MATCHING_DEFAULT: frozenset[ArabicRule] = frozenset(
    {
        ArabicRule.ALEF_NORMALIZE,
        ArabicRule.ALEF_MAQSURA,
        ArabicRule.TATWEEL,
        ArabicRule.DIACRITICS,
        ArabicRule.ARABIC_DIGITS,
        ArabicRule.PERSIAN_LETTERS,
        ArabicRule.PRESENTATION_FORMS,
        ArabicRule.BIDI_MARKS,
        ArabicRule.ZERO_WIDTH,
    }
)
SEARCH_DEFAULT = MATCHING_DEFAULT

_MAPS: dict[ArabicRule, dict[int, str]] = {
    ArabicRule.ALEF_NORMALIZE: {0x0623: "\u0627", 0x0625: "\u0627", 0x0622: "\u0627", 0x0671: "\u0627"},
    ArabicRule.ALEF_MAQSURA: {0x0649: "\u064a"},
    ArabicRule.TAA_MARBUTA: {0x0629: "\u0647"},
    ArabicRule.HAMZA_CARRIERS: {0x0624: "\u0648", 0x0626: "\u064a"},
    ArabicRule.TATWEEL: {0x0640: ""},
    ArabicRule.DIACRITICS: {
        **dict.fromkeys(range(0x064B, 0x0660), ""),  # fathatan .. wavy hamza below
        0x0670: "",  # superscript alef
        **dict.fromkeys(range(0x06D6, 0x06DD), ""),  # small high ligatures
        **dict.fromkeys(range(0x06DF, 0x06E5), ""),
        0x06E7: "",
        0x06E8: "",
        **dict.fromkeys(range(0x06EA, 0x06EE), ""),
    },
    ArabicRule.ARABIC_DIGITS: {
        **{0x0660 + i: str(i) for i in range(10)},
        **{0x06F0 + i: str(i) for i in range(10)},
    },
    ArabicRule.PERSIAN_LETTERS: {0x06A9: "\u0643", 0x06CC: "\u064a"},
    ArabicRule.BIDI_MARKS: {
        0x200E: "",
        0x200F: "",
        0x061C: "",  # Arabic letter mark
        **dict.fromkeys(range(0x202A, 0x202F), ""),
        **dict.fromkeys(range(0x2066, 0x206A), ""),
    },
    ArabicRule.ZERO_WIDTH: {0x200B: "", 0xFEFF: "", 0x2060: ""},
    ArabicRule.ZERO_WIDTH_JOINERS: {0x200C: "", 0x200D: ""},
}

# Applied first: presentation forms must become base letters before the letter maps run.
_PRESENTATION = re.compile("[\ufb50-\ufdff\ufe70-\ufeff]")
_tables: dict[frozenset[ArabicRule], dict[int, str]] = {}


def _table(rules: frozenset[ArabicRule]) -> dict[int, str]:
    table = _tables.get(rules)
    if table is None:
        table = {}
        # Order matters only for overlapping keys; none of the maps overlap.
        for rule in ArabicRule:
            if rule in rules and rule in _MAPS:
                table.update(_MAPS[rule])
        _tables[rules] = table
    return table


def _base_form(m: re.Match[str]) -> str:
    ch = m.group(0)
    if ch == "\ufeff":  # BOM / ZWNBSP lives in this block but is not a presentation form
        return ch
    return unicodedata.normalize("NFKC", ch)


def normalize_arabic(text: str, rules: frozenset[ArabicRule] = MATCHING_DEFAULT) -> str:
    """Apply the enabled rules. Never call this on data that is written back to a file."""
    if not text:
        return text
    if ArabicRule.PRESENTATION_FORMS in rules:
        text = _PRESENTATION.sub(_base_form, text)
    # NFC first: decomposed sequences (alef + U+0654) become the composed letter the maps know.
    text = unicodedata.normalize("NFC", text)
    return text.translate(_table(rules))


_INVISIBLE_NAMES = {
    0x200B: "ZERO WIDTH SPACE",
    0x200C: "ZERO WIDTH NON-JOINER",
    0x200D: "ZERO WIDTH JOINER",
    0x200E: "LEFT-TO-RIGHT MARK",
    0x200F: "RIGHT-TO-LEFT MARK",
    0x061C: "ARABIC LETTER MARK",
    0x2060: "WORD JOINER",
    0xFEFF: "ZERO WIDTH NO-BREAK SPACE",
    0x00A0: "NO-BREAK SPACE",
    **{c: unicodedata.name(chr(c)) for c in range(0x202A, 0x202F)},
    **{c: unicodedata.name(chr(c)) for c in range(0x2066, 0x206A)},
}


def invisible_characters(text: str) -> list[tuple[int, str]]:
    """(index, Unicode name) of every invisible / direction character (FR-04.03 display)."""
    return [(i, _INVISIBLE_NAMES[ord(ch)]) for i, ch in enumerate(text) if ord(ch) in _INVISIBLE_NAMES]
