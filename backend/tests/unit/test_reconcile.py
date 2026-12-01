"""Pure rules of merge planning, reconciliation categories, duplicate kinds and cohesion."""

from __future__ import annotations

import pytest

from app.domain.rules.matching import (
    COHESION_LOW,
    COHESION_OK,
    Comparator,
    DuplicateKind,
    MatchClass,
    Thresholds,
    cohesion_flag,
    duplicate_kind,
)
from app.domain.rules.reconcile import (
    Category,
    CellState,
    FieldPair,
    FieldSource,
    SourceKind,
    categorize,
    cell_state,
    copy_value,
    diff,
    field_pairs,
    plan_transfer,
)
from app.domain.value_objects.cell import EMPTY, CellValue

S = lambda raw: CellValue("s", raw)  # noqa: E731
N = lambda raw: CellValue("n", raw)  # noqa: E731


@pytest.mark.parametrize(
    ("left", "right", "state"),
    [
        (S("أحمد"), S("أحمد "), CellState.EQUAL),  # trailing space is not a difference
        (S("أحمد"), S("احمد"), CellState.DIFFERENT),
        (None, S("x"), CellState.MISSING_LEFT),
        (S("x"), EMPTY, CellState.MISSING_RIGHT),
        (S("  "), None, CellState.BOTH_MISSING),
        (N("1"), N("1"), CellState.EQUAL),
        (N("1"), S("1"), CellState.DIFFERENT),  # number vs text is shown, not hidden
        (CellValue("f", "", formula="A1", cached=N("5")), N("5"), CellState.EQUAL),
    ],
)
def test_cell_state(left: CellValue | None, right: CellValue | None, state: CellState) -> None:
    assert cell_state(left, right) is state


def test_field_pairs_same_sheet_and_two_sheets() -> None:
    same = field_pairs({1: "a", 2: "b"}, {1: "a", 2: "b"}, same_sheet=True)
    assert [(p.left_col, p.right_col) for p in same] == [(1, 1), (2, 2)]
    left = {1: "الرقم", 2: "الاسم", 3: "المدينة", 4: "ملاحظة"}
    right = {1: "الاسم الكامل", 2: "رقم الهوية", 3: "  المدينة ", 5: "ملاحظة"}
    two = field_pairs(left, right, same_sheet=False, mapped=[(1, 2), (2, 1), (1, 3)])
    # profile mapping first (a column used once), then equal headers (normalised whitespace)
    assert [(p.left_col, p.right_col) for p in two] == [(1, 2), (2, 1), (3, 3), (4, 5)]


def test_categories() -> None:
    e, d, m = CellState.EQUAL, CellState.DIFFERENT, CellState.MISSING_RIGHT
    assert categorize([e, e, CellState.BOTH_MISSING], conflicting=False) is Category.IDENTICAL
    assert categorize([e, m], conflicting=False) is Category.MISSING_FIELDS
    assert categorize([e, d, m], conflicting=False) is Category.PARTIAL
    assert categorize([e, e], conflicting=True) is Category.CONFLICT
    pairs = [FieldPair(1, 2, None), FieldPair(2, 1, None)]
    assert diff(pairs, [S("1"), S("a")], [S("b"), S("1")]) == [CellState.EQUAL, CellState.DIFFERENT]


PAIRS = [FieldPair(c, c, None) for c in (1, 2, 3, 4)]
PRIMARY = [S("1002"), S("فاطمه"), None, S("قديم")]
SECONDARY = [S("1002"), S("فاطمة"), S("077"), S("جديد")]


def test_strict_plan_lists_unresolved_fields() -> None:
    plan = plan_transfer(PAIRS, PRIMARY, SECONDARY, [FieldSource(2, SourceKind.PRIMARY)], strict=True)
    assert plan.cells == () and plan.unresolved == (3, 4)  # missing on primary + different


def test_plan_writes_only_chosen_cells() -> None:
    sources = [
        FieldSource(2, SourceKind.SECONDARY),
        FieldSource(3, SourceKind.SECONDARY),
        FieldSource(4, SourceKind.CUSTOM, value=S("مدمج")),
        FieldSource(1, SourceKind.SECONDARY),  # equal: nothing to write
    ]
    plan = plan_transfer(PAIRS, PRIMARY, SECONDARY, sources, strict=True)
    assert plan.unresolved == ()
    assert [(c.col, c.new.raw) for c in plan.cells] == [(2, "فاطمة"), (3, "077"), (4, "مدمج")]
    assert plan.destructive  # cols 2 and 4 held values


def test_plan_fill_only_is_not_destructive_and_lenient_mode_ignores_the_rest() -> None:
    plan = plan_transfer(PAIRS, PRIMARY, SECONDARY, [FieldSource(3, SourceKind.SECONDARY)], strict=False)
    assert [c.col for c in plan.cells] == [3] and not plan.destructive and plan.unresolved == ()


def test_plan_uses_the_mapped_or_explicit_other_column() -> None:
    pairs = [FieldPair(1, 2, None)]
    plan = plan_transfer(
        pairs, [S("a")], [S("x"), S("b")], [FieldSource(1, SourceKind.SECONDARY)], strict=False
    )
    assert plan.cells[0].new.raw == "b" and plan.cells[0].other_col == 2
    plan = plan_transfer(
        pairs, [S("a")], [S("x"), S("b")], [FieldSource(1, SourceKind.SECONDARY, 1)], strict=False
    )
    assert plan.cells[0].new.raw == "x"
    with pytest.raises(ValueError, match="no column"):
        plan_transfer([], [S("a")], [S("b")], [FieldSource(1, SourceKind.SECONDARY)], strict=False)


def test_copied_values_drop_style_and_formulas() -> None:
    v = copy_value(CellValue("f", "", formula="Sheet2!A1", cached=CellValue("n", "7", style=3), style=4))
    assert (v.t, v.raw, v.formula, v.style) == ("n", "7", None, None)
    assert copy_value(None).is_empty
    assert copy_value(CellValue("s", "x", rich=True, style=2)) == CellValue("s", "x")


def _reason(comparator: str, present: bool, similarity: float | None) -> dict[str, object]:
    return {"comparator": comparator, "present": present, "similarity": similarity}


def test_duplicate_kind() -> None:
    ident = Comparator.IDENTIFIER.value
    assert duplicate_kind(MatchClass.EXACT, 100, []) is DuplicateKind.EXACT
    by_id = [_reason(ident, True, 1.0), _reason("token_sort", True, 0.8)]
    assert duplicate_kind(MatchClass.HIGH, 92, by_id) is DuplicateKind.BY_ID
    partial = [_reason("token_sort", True, 1.0), _reason(ident, False, None)]
    assert duplicate_kind(MatchClass.HIGH, 100, partial) is DuplicateKind.PARTIAL
    fuzzy = [_reason("token_sort", True, 0.9), _reason(ident, True, 0.0)]
    assert duplicate_kind(MatchClass.MEDIUM, 80, fuzzy) is DuplicateKind.FUZZY


def test_cohesion_flag() -> None:
    t = Thresholds()
    assert cohesion_flag(50, 2, t) is None  # pairs need no cohesion check
    assert cohesion_flag(t.medium, 3, t) == COHESION_OK
    assert cohesion_flag(t.medium - 1, 3, t) == COHESION_LOW  # A~B, B~C but A and C differ
    assert cohesion_flag(None, 300, t) == COHESION_LOW  # too large to check -> review it
