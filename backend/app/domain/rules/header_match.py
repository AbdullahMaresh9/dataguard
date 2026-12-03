"""Header names: normalisation and synonym groups for automatic field detection (Phase 8.1).

Two sheets rarely use the same words for the same field ("الاسم الرباعي" / "اسم المستفيد",
"رقم الهوية" / "الرقم الوطني", "الجوال" / "رقم الهاتف"). Headers are normalised (Arabic letter
variants, diacritics, tatweel, punctuation, the article "ال"), then compared directly and through
the synonym groups below. Used by column suggestions and by rule templates kept by header name.
"""

from __future__ import annotations

from app.domain.rules.matching import Normalization, normalize_text

# Each group: words/phrases that name the same field. Matching is on normalised words.
SYNONYMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "name",
        (
            "الاسم",
            "الاسم الرباعي",
            "الاسم الثلاثي",
            "الاسم الكامل",
            "اسم المستفيد",
            "اسم الطالب",
            "اسم الموظف",
            "اسم رب الاسرة",
            "اسم المواطن",
            "الاسم الرباعي واللقب",
            "name",
            "full name",
        ),
    ),
    (
        "national_id",
        (
            "رقم الهوية",
            "الهوية",
            "رقم البطاقة",
            "البطاقة الشخصية",
            "رقم البطاقة الشخصية",
            "الرقم الوطني",
            "الرقم القومي",
            "رقم الهوية الوطنية",
            "national id",
            "id number",
        ),
    ),
    (
        "phone",
        (
            "الجوال",
            "رقم الجوال",
            "الهاتف",
            "رقم الهاتف",
            "التلفون",
            "رقم التلفون",
            "موبايل",
            "رقم الموبايل",
            "رقم التواصل",
            "phone",
            "mobile",
            "tel",
        ),
    ),
    ("birth_date", ("تاريخ الميلاد", "الميلاد", "تاريخ الولادة", "birth date", "date of birth", "dob")),
    ("gender", ("الجنس", "النوع", "gender", "sex")),
    ("governorate", ("المحافظة", "governorate", "province")),
    ("district", ("المديرية", "المنطقة", "الحي", "district", "area")),
    ("address", ("العنوان", "السكن", "مكان السكن", "address")),
    ("email", ("البريد", "البريد الالكتروني", "الايميل", "email", "e-mail")),
    ("record_no", ("م", "الرقم", "الرقم التسلسلي", "التسلسل", "رقم", "no", "serial")),
    ("status", ("الحالة", "الوضع", "status")),
    ("notes", ("ملاحظات", "الملاحظات", "ملاحظة", "notes", "remarks")),
    ("family_size", ("عدد الافراد", "عدد افراد الاسرة", "حجم الاسرة", "family size")),
    ("department", ("القسم", "الادارة", "department")),
    ("amount", ("المبلغ", "القيمة", "amount", "value")),
)

_NORM = Normalization(punctuation=True)


def _strip_article(word: str) -> str:
    if len(word) > 3 and word.startswith("ال"):
        return word[2:]
    return word


def normalise_header(text: str | None) -> str:
    """Comparable form: Arabic variants unified, punctuation removed, each word without "ال"."""
    words = normalize_text(text or "", _NORM).split()
    return " ".join(_strip_article(w) for w in words)


_GROUP_OF: dict[str, str] = {normalise_header(s): key for key, group in SYNONYMS for s in group}


def header_group(text: str | None) -> str | None:
    """The synonym group a header belongs to (exact phrase first, then its longest known prefix)."""
    h = normalise_header(text)
    if not h:
        return None
    if h in _GROUP_OF:
        return _GROUP_OF[h]
    words = h.split()
    for n in range(len(words) - 1, 0, -1):  # "رقم الجوال الاساسي" -> "رقم الجوال"
        key = " ".join(words[:n])
        if key in _GROUP_OF and (n > 1 or len(words[0]) > 2):
            return _GROUP_OF[key]
    return None


def same_header(a: str | None, b: str | None) -> bool:
    """Same field by name: equal after normalisation, or in the same synonym group."""
    ha, hb = normalise_header(a), normalise_header(b)
    if not ha or not hb:
        return False
    if ha == hb:
        return True
    ga, gb = header_group(a), header_group(b)
    return ga is not None and ga == gb
