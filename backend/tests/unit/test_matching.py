"""Matching domain + engine (ADR-020/021, FR-06; TESTING_STRATEGY §3 properties, TEST K)."""

# ruff: noqa: RUF001 - Arabic letters and digits are the test data

from __future__ import annotations

import random
from collections.abc import Sequence

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.errors import BlockingRequiredError, TooManyPairsError
from app.domain.interfaces.matching import MatchSpec
from app.domain.rules.matching import (
    CLASS_RANK,
    Blocking,
    BlockingKey,
    BlockMethod,
    Comparator,
    ConflictPolicy,
    FieldRole,
    GroupType,
    MatchClass,
    MatchConfigError,
    MatchField,
    MissingPolicy,
    Normalization,
    Thresholds,
    block_key,
    check_config,
    default_blocking,
    field_kind,
    group_class,
    group_pairs,
    normalize_text,
    prepare,
    score_pair,
)
from app.domain.value_objects.cell import CellValue
from app.infrastructure.matching.engine import RapidFuzzEngine, score_mask

T = Thresholds()
ENGINE = RapidFuzzEngine()


def _noop() -> None:
    return None


def _ignore(_: float) -> None:
    return None


# ------------------------------------------------------------------ strategies
weights = st.sampled_from([0.5, 1.0, 1.5, 2.0, 3.0, 7.0])
sims = st.one_of(st.none(), st.sampled_from([0.0, 0.5, 0.6, 0.75, 0.9, 1.0]), st.floats(0, 1))
fields_st = st.builds(
    MatchField,
    source_col=st.just(1),
    target_col=st.just(1),
    comparator=st.sampled_from([Comparator.RATIO, Comparator.IDENTIFIER]),
    weight=weights,
    required=st.booleans(),
    field_threshold=st.one_of(st.none(), st.sampled_from([50.0, 80.0])),
    missing_policy=st.one_of(st.none(), st.sampled_from(list(MissingPolicy))),
    conflict_policy=st.sampled_from(list(ConflictPolicy)),
)
thresholds_st = st.sampled_from(
    [T, Thresholds(95, 80, 50), Thresholds(80, 60, 40, 0.3), Thresholds(100, 100, 0)]
)
policy_st = st.sampled_from(list(MissingPolicy))


@st.composite
def pair_case(draw: st.DrawFn) -> tuple[list[MatchField], list[float | None]]:
    fields = draw(st.lists(fields_st, min_size=1, max_size=6))
    return fields, [draw(sims) for _ in fields]


def _rank(fields: Sequence[MatchField], s: Sequence[float | None], t: Thresholds, p: MissingPolicy) -> int:
    return CLASS_RANK[score_pair(fields, s, t, p).classification]


# ------------------------------------------------------------------ ADR-020 properties
@settings(max_examples=400, deadline=None)
@given(pair_case(), thresholds_st, policy_st)
def test_engine_prefilter_equals_domain(
    case: tuple[list[MatchField], list[float | None]], t: Thresholds, policy: MissingPolicy
) -> None:
    """The vectorised pre-filter keeps exactly the pairs the domain classifies above None."""
    fields, values = case
    spec = MatchSpec(tuple(fields), [], None, [], None, [], 2000, None, t, policy, 10, 10)
    arr = [np.array([v if v is not None else 0.0]) for v in values]
    pres = [np.array([v is not None]) for v in values]
    kept = bool(score_mask(fields, arr, pres, spec)[0])
    assert kept == (score_pair(fields, values, t, policy).classification is not MatchClass.NONE)


@settings(max_examples=300, deadline=None)
@given(pair_case(), fields_st, thresholds_st, policy_st)
def test_adding_an_empty_field_never_raises_score_or_class(
    case: tuple[list[MatchField], list[float | None]], extra: MatchField, t: Thresholds, policy: MissingPolicy
) -> None:
    fields, values = case
    before = score_pair(fields, values, t, policy)
    after = score_pair([*fields, extra], [*values, None], t, policy)
    assert after.score <= before.score + 1e-9
    assert CLASS_RANK[after.classification] <= CLASS_RANK[before.classification]
    assert after.coverage <= before.coverage + 1e-9


@settings(max_examples=300, deadline=None)
@given(pair_case(), st.data(), thresholds_st)
def test_emptying_a_penalized_field_never_raises_score_or_class(
    case: tuple[list[MatchField], list[float | None]], data: st.DataObject, t: Thresholds
) -> None:
    """Removing data never raises the classification. Holds for fields under ``penalize``
    without a conflict policy; see the ADR-020 clarification in PHASE6_REPORT (skip)."""
    fields, values = case
    fields = [
        MatchField(
            1,
            1,
            f.comparator,
            f.weight,
            f.role,
            f.required,
            f.field_threshold,
            missing_policy=MissingPolicy.PENALIZE,
        )
        for f in fields
    ]
    i = data.draw(st.integers(0, len(fields) - 1))
    emptied = [None if k == i else v for k, v in enumerate(values)]
    before = score_pair(fields, values, t, MissingPolicy.PENALIZE)
    after = score_pair(fields, emptied, t, MissingPolicy.PENALIZE)
    assert after.score <= before.score + 1e-9
    assert CLASS_RANK[after.classification] <= CLASS_RANK[before.classification]


def test_skip_policy_can_raise_the_score_but_never_reaches_exact() -> None:
    """Documented ADR-020 behaviour of ``skip``: a disagreeing field that becomes empty leaves the
    score, but coverage then blocks Exact and, below minCoverage, anything above Low."""
    fields = [MatchField(1, 1, Comparator.RATIO) for _ in range(5)]
    full = score_pair(fields, [1, 1, 1, 1, 0.0], T, MissingPolicy.SKIP)
    gap = score_pair(fields, [1, 1, 1, 1, None], T, MissingPolicy.SKIP)
    assert full.classification is MatchClass.MEDIUM and gap.score == 100.0
    assert gap.classification is MatchClass.HIGH  # not exact: coverage 0.8
    sparse = score_pair(fields, [1, 1, None, None, None], T, MissingPolicy.SKIP)
    assert sparse.classification is MatchClass.LOW and "INSUFFICIENT_EVIDENCE" in sparse.flags


@settings(max_examples=300, deadline=None)
@given(pair_case(), thresholds_st, policy_st)
def test_exact_requires_full_coverage(
    case: tuple[list[MatchField], list[float | None]], t: Thresholds, policy: MissingPolicy
) -> None:
    fields, values = case
    r = score_pair(fields, values, t, policy)
    if r.classification is MatchClass.EXACT:
        assert all(v == 1.0 for v in values) and r.coverage == 1.0


@settings(max_examples=300, deadline=None)
@given(pair_case(), thresholds_st, policy_st)
def test_conflict_override(
    case: tuple[list[MatchField], list[float | None]], t: Thresholds, policy: MissingPolicy
) -> None:
    fields, values = case
    r = score_pair(fields, values, t, policy)
    conflict = any(
        f.conflict_policy is ConflictPolicy.CONFLICT_IF_DIFFERENT and v is not None and v < 1.0
        for f, v in zip(fields, values, strict=True)
    )
    if conflict:
        assert r.classification in (MatchClass.CONFLICTING, MatchClass.NONE)


def test_score_formula_and_reasons() -> None:
    name = MatchField(2, 1, Comparator.TOKEN_SORT, weight=2)
    phone = MatchField(4, 3, Comparator.IDENTIFIER, weight=1)
    birth = MatchField(3, 4, Comparator.DATE_EQUAL, weight=1, missing_policy=MissingPolicy.PENALIZE)
    r = score_pair(
        [name, phone, birth], [0.9, None, None], T, MissingPolicy.SKIP, [("a", "b"), ("", "x"), ("", "")]
    )
    assert r.score == pytest.approx(100 * 2 * 0.9 / 3)  # phone skipped, birth penalised
    assert r.coverage == pytest.approx(0.5)
    assert [x.present for x in r.reasons] == [True, False, False]
    assert r.reasons[0].contribution == pytest.approx(60.0)
    assert r.reasons[0].to_dict()["left"] == "a"


def test_field_threshold_zeroes_weak_similarity() -> None:
    f = MatchField(1, 1, Comparator.RATIO, field_threshold=80)
    assert score_pair([f], [0.79], T, MissingPolicy.SKIP).score == 0.0
    assert score_pair([f], [0.8], T, MissingPolicy.SKIP).score == pytest.approx(80.0)


# ------------------------------------------------------------------ normalisation / comparators
arabic_text = st.text(
    alphabet="ابتةثجحخدذرزسشصضطظعغفقكلمنهويىئؤأإآء ًٌٍَُِّْـ٠١٢٣ABCabc 123\u200f\u00a0-.", max_size=30
)


@settings(max_examples=300, deadline=None)
@given(arabic_text, st.booleans(), st.booleans(), st.booleans())
def test_normalize_is_idempotent(text: str, taa: bool, punct: bool, digits: bool) -> None:
    n = Normalization(taa_marbuta=taa, punctuation=punct, digits=digits)
    once = normalize_text(text, n)
    assert normalize_text(once, n) == once


def test_arabic_normalisation_for_matching() -> None:
    n = Normalization()
    assert normalize_text("إبراهيم  أحمد", n) == normalize_text("ابراهيم احمد", n)
    assert normalize_text("مُحَمَّد", n) == normalize_text("محمد", n)
    assert normalize_text("فاطمة", n) != normalize_text("فاطمه", n)  # taa marbuta is opt-in
    assert normalize_text("فاطمة", Normalization(taa_marbuta=True)) == normalize_text(
        "فاطمه", n.__class__(taa_marbuta=True)
    )
    assert normalize_text("١٢٣", n) == "123"


def test_prepare_per_comparator() -> None:
    cell = CellValue(t="s", raw=" 00١٢٣-45 ")
    assert prepare(cell, MatchField(1, 1, Comparator.IDENTIFIER)) == "0012345"
    lz = MatchField(1, 1, Comparator.IDENTIFIER, normalization=Normalization(leading_zeros=True))
    assert prepare(cell, lz) == "12345"
    assert (
        prepare(CellValue(t="s", raw="15/01/2001"), MatchField(1, 1, Comparator.DATE_EQUAL)) == "2001-01-15"
    )
    assert prepare(CellValue(t="d", raw="2001-01-15T00:00:00"), MatchField(1, 1, Comparator.DATE_EQUAL)) == (
        "2001-01-15"
    )
    assert prepare(CellValue(t="z"), MatchField(1, 1, Comparator.RATIO)) == ""
    assert prepare(CellValue(t="s", raw="   "), MatchField(1, 1, Comparator.RATIO)) == ""
    assert (
        prepare(CellValue(t="s", raw="1,250.50"), MatchField(1, 1, Comparator.NUMERIC_TOLERANCE)) == "1250.50"
    )


symmetric = st.sampled_from(
    [Comparator.EXACT, Comparator.RATIO, Comparator.TOKEN_SORT, Comparator.TOKEN_SET, Comparator.IDENTIFIER]
)


@settings(max_examples=300, deadline=None)
@given(symmetric, arabic_text, arabic_text)
def test_similarity_is_symmetric_and_bounded(c: Comparator, a: str, b: str) -> None:
    s = ENGINE.similarity(c, a, b)
    assert s == ENGINE.similarity(c, b, a)
    assert 0.0 <= s <= 1.0
    if not a or not b:
        assert s == 0.0  # empty never counts as equal


def test_numeric_tolerance() -> None:
    assert ENGINE.similarity(Comparator.NUMERIC_TOLERANCE, "100", "100.4", 0.5) == 1.0
    assert ENGINE.similarity(Comparator.NUMERIC_TOLERANCE, "100", "101", 0.5) == 0.0
    assert ENGINE.similarity(Comparator.NUMERIC_TOLERANCE, "abc", "abc", 0.5) == 1.0


# ------------------------------------------------------------------ config / blocking keys / groups
def test_check_config_rejects_misleading_profiles() -> None:
    f = MatchField(1, 2, Comparator.RATIO)
    with pytest.raises(MatchConfigError):
        check_config([f, f], T, Blocking(), self_match=False)
    with pytest.raises(MatchConfigError):
        check_config([f], T, Blocking(), self_match=True)
    with pytest.raises(MatchConfigError):
        check_config([f], Thresholds(50, 75, 60), Blocking(), self_match=False)
    with pytest.raises(MatchConfigError):
        check_config([f], T, Blocking((BlockingKey(9, BlockMethod.EXACT),)), self_match=False)
    check_config([f], T, Blocking((BlockingKey(1, BlockMethod.PREFIX, 3),)), self_match=False)


def test_block_keys_and_defaults() -> None:
    assert block_key("عبد الرحمن يحيى", BlockingKey(1, BlockMethod.FIRST_TOKEN)) == "عبد الرحمن"
    assert block_key("نور الدين علي", BlockingKey(1, BlockMethod.LAST_TOKEN)) == "علي"
    assert block_key("ab cdef", BlockingKey(1, BlockMethod.PREFIX, 3)) == "abc"
    assert block_key("", BlockingKey(1, BlockMethod.EXACT)) == ""
    ident = MatchField(1, 1, Comparator.IDENTIFIER, role=FieldRole.PRIMARY)
    name = MatchField(2, 2, Comparator.TOKEN_SORT, role=FieldRole.PRIMARY)
    other = MatchField(3, 3, Comparator.RATIO)
    keys = default_blocking([ident, name, other])
    assert [(k.source_col, k.method) for k in keys] == [
        (1, BlockMethod.EXACT),
        (2, BlockMethod.FIRST_TOKEN),
        (2, BlockMethod.LAST_TOKEN),
    ]
    assert default_blocking([other]) == ()


@pytest.mark.parametrize(
    ("header", "values", "kind"),
    [
        ("الرقم الوطني", ["1001", "1002"], "identifier"),  # short ids: import inference says "text"
        ("Student No", ["A12", "B7"], "identifier"),
        ("الاسم", ["احمد علي"], "name"),
        ("تاريخ الميلاد", ["2001-01-15", "15/02/2002"], "date"),  # not a phone number
        ("الهاتف", ["0771234567"], "phone"),
        ("رقم الهاتف", ["0771234567"], "phone"),
        ("البريد", ["a@b.ye"], "email"),
        ("ملاحظات", ["تسجيل أول"], "text"),
        ("تاريخ", ["غير معروف"], "text"),  # values contradict the header
        ("", ["1001", "1002"], "identifier"),
        ("الاسم", [], "name"),
    ],
)
def test_field_kind_for_suggestions(header: str, values: list[str], kind: str) -> None:
    assert field_kind(header, values) == kind


def test_group_pairs_types() -> None:
    pairs = [(0, 0), (1, 1), (1, 2), (3, 4), (5, 4), (6, 6), (7, 6), (7, 7)]
    groups = group_pairs(pairs, self_match=False)
    assert [(g.members, g.group_type) for g in groups] == [
        ((0,), GroupType.PAIR),
        ((1, 2), GroupType.ONE_TO_MANY),
        ((3, 4), GroupType.MANY_TO_ONE),
        ((5, 6, 7), GroupType.MANY_TO_MANY),
    ]
    dup = group_pairs([(0, 1), (1, 2), (4, 5)], self_match=True)
    assert [g.members for g in dup] == [(0, 1), (2,)]
    assert {g.group_type for g in dup} == {GroupType.DUPLICATE_CLUSTER}
    assert group_class([MatchClass.HIGH, MatchClass.CONFLICTING]) is MatchClass.CONFLICTING
    assert group_class([MatchClass.LOW, MatchClass.EXACT]) is MatchClass.EXACT


# ------------------------------------------------------------------ engine
def _spec(
    fields: Sequence[MatchField],
    left: Sequence[Sequence[str]],
    right: Sequence[Sequence[str]] | None,
    keys: Sequence[BlockingKey] = (),
    *,
    max_block: int = 2000,
    window: int | None = None,
    full_limit: int = 1_000_000,
    max_pairs: int = 10_000_000,
) -> MatchSpec:
    pos = {f.source_col: i for i, f in enumerate(fields)}
    lk = [[block_key(v, k) for v in left[pos[k.source_col]]] for k in keys]
    rk = None if right is None else [[block_key(v, k) for v in right[pos[k.source_col]]] for k in keys]
    return MatchSpec(
        tuple(fields),
        left,
        right,
        lk,
        rk,
        [f"{k.source_col}:{k.method.value}" for k in keys],
        max_block,
        window,
        T,
        MissingPolicy.SKIP,
        full_limit,
        max_pairs,
        [pos[k.source_col] for k in keys],
    )


def _people(n: int, seed: int) -> tuple[list[list[str]], list[list[str]], set[tuple[int, int]]]:
    """Synthetic labelled data: names + ids + phones, right side = noisy copies of some left."""
    rng = random.Random(seed)  # noqa: S311 - reproducible test data
    first = ["محمد", "احمد", "علي", "خالد", "سالم", "فاطمه", "مريم", "سعيد", "يوسف", "عمر", "حسن", "نور"]
    last = ["الحميري", "العولقي", "باوزير", "اليافعي", "الكثيري", "بن علي", "الصبيحي", "العدني", "المحضار"]
    names, ids, phones = [], [], []
    for i in range(n):
        names.append(f"{rng.choice(first)} {rng.choice(first)} {rng.choice(first)} {rng.choice(last)}")
        ids.append(str(100000 + i * 7))
        phones.append(f"77{rng.randrange(10**7):07d}")
    r_names, r_ids, r_phones = [], [], []
    truth: set[tuple[int, int]] = set()
    for i in rng.sample(range(n), n // 2):
        name = names[i]
        noise = rng.random()
        if noise < 0.3:
            parts = name.split(" ")
            parts[1], parts[2] = parts[2], parts[1]
            name = " ".join(parts)
        elif noise < 0.5:
            name = name.replace("ه", "ة", 1)
        r_names.append(name)
        r_ids.append(ids[i] if rng.random() < 0.85 else "")
        r_phones.append(phones[i] if rng.random() < 0.7 else "")
        truth.add((i, len(r_names) - 1))
    for _ in range(n // 4):  # unrelated people
        r_names.append(f"{rng.choice(first)} {rng.choice(first)} {rng.choice(last)}")
        r_ids.append(str(900000 + rng.randrange(10**5)))
        r_phones.append(f"71{rng.randrange(10**7):07d}")
    return [ids, names, phones], [r_ids, r_names, r_phones], truth


ID_F = MatchField(
    1, 1, Comparator.IDENTIFIER, 3, FieldRole.PRIMARY, conflict_policy=ConflictPolicy.CONFLICT_IF_DIFFERENT
)
NAME_F = MatchField(2, 2, Comparator.TOKEN_SORT, 2, FieldRole.PRIMARY)
PHONE_F = MatchField(3, 3, Comparator.IDENTIFIER, 1)
FIELDS = (ID_F, NAME_F, PHONE_F)
KEYS = (BlockingKey(1, BlockMethod.EXACT), BlockingKey(2, BlockMethod.LAST_TOKEN))


def _classified(spec: MatchSpec) -> dict[tuple[int, int], MatchClass]:
    out = ENGINE.match(spec, _noop, _ignore)
    return {
        (p.left, p.right): score_pair(spec.fields, p.sims, T, MissingPolicy.SKIP).classification
        for p in out.pairs
    }


def test_precision_recall_on_labelled_data() -> None:
    """Medium+ is precise; nothing true is lost: pairs below Medium are exactly those with too
    little evidence (ID missing -> coverage 0.5 < 0.6), shown as Low + INSUFFICIENT_EVIDENCE."""
    left, right, truth = _people(600, seed=7)
    spec = _spec(FIELDS, left, right, KEYS)
    out = ENGINE.match(spec, _noop, _ignore)
    assert out.stats["comparisons"] < out.stats["possiblePairs"] / 5  # blocking works
    scored = {(p.left, p.right): score_pair(FIELDS, p.sims, T, MissingPolicy.SKIP) for p in out.pairs}
    strong = {
        k
        for k, r in scored.items()
        if r.classification in (MatchClass.EXACT, MatchClass.HIGH, MatchClass.MEDIUM)
    }
    tp = len(strong & truth)
    precision = tp / max(1, len(strong))
    assert precision >= 0.97, precision
    assert len(truth & set(scored)) / len(truth) >= 0.99  # candidate recall
    weak = [scored[k] for k in truth - strong if k in scored]
    assert all(r.classification is MatchClass.LOW and "INSUFFICIENT_EVIDENCE" in r.flags for r in weak)
    assert tp / len(truth) >= 0.8


def test_blocking_keeps_the_pairs_full_comparison_finds() -> None:
    """Every Medium+ pair that shares a key in full comparison is also found with blocking."""
    left, right, _ = _people(120, seed=3)
    full = _classified(_spec(FIELDS, left, right))
    blocked = _classified(_spec(FIELDS, left, right, KEYS))
    for (li, ri), cls in full.items():
        shares = (left[0][li] == right[0][ri] and left[0][li]) or (
            block_key(left[1][li], KEYS[1]) == block_key(right[1][ri], KEYS[1])
        )
        if shares:
            assert blocked.get((li, ri)) == cls
    assert set(blocked) <= set(full)


def test_engine_is_deterministic() -> None:
    left, right, _ = _people(300, seed=11)
    a = ENGINE.match(_spec(FIELDS, left, right, KEYS), _noop, _ignore)
    b = ENGINE.match(_spec(FIELDS, left, right, KEYS), _noop, _ignore)
    assert a.pairs == b.pairs and a.stats == b.stats
    assert [(p.left, p.right) for p in a.pairs] == sorted((p.left, p.right) for p in a.pairs)


def test_self_match_pairs_are_unordered_and_unique() -> None:
    left, _, _ = _people(200, seed=5)
    left[1][10] = left[1][3]
    left[0][10] = left[0][3]
    out = ENGINE.match(_spec(FIELDS, left, None, KEYS), _noop, _ignore)
    pairs = [(p.left, p.right) for p in out.pairs]
    assert all(a < b for a, b in pairs) and len(pairs) == len(set(pairs))
    assert (3, 10) in pairs
    assert out.stats["possiblePairs"] == 200 * 199 // 2


def test_blocking_required_and_pair_limits() -> None:
    left, right, _ = _people(60, seed=1)
    with pytest.raises(BlockingRequiredError):
        ENGINE.match(_spec(FIELDS, left, right, full_limit=100), _noop, _ignore)
    with pytest.raises(TooManyPairsError):
        ENGINE.match(_spec(FIELDS, left, right, KEYS, max_pairs=3), _noop, _ignore)


def test_oversized_blocks_are_reported_and_windowed() -> None:
    n = 50
    same = [["x"] * n, [f"name {i:03d} same" for i in range(n)], [""] * n]
    spec = _spec(FIELDS, same, same, (BlockingKey(1, BlockMethod.EXACT),), max_block=10)
    out = ENGINE.match(spec, _noop, _ignore)
    assert out.stats["oversizedBlocks"] and out.stats["comparisons"] == 0
    win = _spec(FIELDS, same, same, (BlockingKey(1, BlockMethod.EXACT),), max_block=10, window=3)
    out = ENGINE.match(win, _noop, _ignore)
    assert 0 < out.stats["comparisons"] < n * n


def test_window_orders_by_the_key_field_not_the_first_column() -> None:
    """Inside an oversized name block the neighbours must be the closest *names*: the ids are
    assigned so that sorting by id would put each duplicate far from its original."""
    n = 40
    names = [f"محمد {chr(0x0628 + i % 20)}{i:02d} الحميري" for i in range(n)]
    ids = [str(100_000 + (i * 17) % n * 1000) for i in range(n)]
    left = [[*ids, ""], [*names, names[7]], [""] * (n + 1)]  # last record: id missing, copy of 7
    keys = (BlockingKey(2, BlockMethod.FIRST_TOKEN),)
    out = ENGINE.match(_spec(FIELDS, left, None, keys, max_block=10, window=2), _noop, _ignore)
    assert out.stats["oversized"][0]["handled"] == "window"
    assert out.stats["comparisons"] == n  # n + 1 records, window 2 -> n adjacent pairs
    assert (7, n) in {(p.left, p.right) for p in out.pairs}


def test_window_puts_word_order_variants_side_by_side() -> None:
    n = 30
    names = [f"محمد {chr(0x0628 + i % 25)}ا{i:02d} الحميري" for i in range(n)]
    swapped = "محمد الحميري " + names[4].split()[1]  # same words and first word, another order
    left = [[str(i) for i in range(n)] + [""], [*names, swapped], [""] * (n + 1)]
    keys = (BlockingKey(2, BlockMethod.FIRST_TOKEN),)
    spec = _spec(FIELDS, left, None, keys, max_block=10, window=2)
    assert (4, n) in {(p.left, p.right) for p in ENGINE.match(spec, _noop, _ignore).pairs}


def test_window_two_sheets_pairs_only_cross_side() -> None:
    left = [["1", "2", "3"], ["علي احمد", "علي حسن", "علي سالم"], ["", "", ""]]
    right = [["9", "3"], ["علي حسن", "علي سالم"], ["", ""]]
    keys = (BlockingKey(2, BlockMethod.FIRST_TOKEN),)
    out = ENGINE.match(_spec(FIELDS, left, right, keys, max_block=3, window=2), _noop, _ignore)
    assert out.stats["oversized"][0]["handled"] == "window"
    assert {(p.left, p.right) for p in out.pairs} >= {(1, 0), (2, 1)}


def test_missing_values_never_block_together() -> None:
    left = [["", "", "1"], ["a b", "c d", "e f"], ["", "", ""]]
    right = [["", "1"], ["x y", "e f"], ["", ""]]
    out = ENGINE.match(_spec(FIELDS, left, right, (BlockingKey(1, BlockMethod.EXACT),)), _noop, _ignore)
    assert out.stats["comparisons"] == 1 and out.stats["recordsWithoutKey"] >= 2
