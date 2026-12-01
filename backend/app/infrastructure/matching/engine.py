"""RapidFuzz comparators + blocking index + vectorised ADR-020 scoring (``MatchEngine``).

The score formula mirrors ``app.domain.rules.matching.score_pair`` operation by operation (same
summation order, same float64 arithmetic), so the pre-filter here keeps exactly the pairs the
domain will classify Low or better (tested with Hypothesis). Only kept pairs leave this module.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray
from rapidfuzz import fuzz, process

from app.domain.errors import BlockingRequiredError, TooManyPairsError
from app.domain.interfaces.matching import MatchOutput, MatchSpec, ScoredPair
from app.domain.rules.matching import (
    EPS,
    Comparator,
    ConflictPolicy,
    MatchField,
    MissingPolicy,
    numeric_similarity,
    parse_number,
)

_SCORERS: dict[Comparator, Any] = {
    Comparator.RATIO: fuzz.ratio,
    Comparator.TOKEN_SORT: fuzz.token_sort_ratio,
    Comparator.TOKEN_SET: fuzz.token_set_ratio,
    Comparator.PARTIAL: fuzz.partial_ratio,
}
SCORE_CHUNK = 500_000  # pairs scored at once (bounds memory)
TOP_OVERSIZED = 10

IntArray = NDArray[np.int64]
FloatArray = NDArray[np.float64]


class RapidFuzzEngine:
    def similarity(self, comparator: Comparator, a: str, b: str, tolerance: float = 0.0) -> float:
        if not a or not b:
            return 0.0
        scorer = _SCORERS.get(comparator)
        if scorer is not None:
            return float(scorer(a, b)) / 100.0
        if comparator is Comparator.NUMERIC_TOLERANCE:
            return numeric_similarity(a, b, tolerance)
        return 1.0 if a == b else 0.0

    # ------------------------------------------------------------------ run
    def match(
        self, spec: MatchSpec, cancel: Callable[[], None], progress: Callable[[float], None]
    ) -> MatchOutput:
        self_match = spec.right is None
        n_left = len(spec.left[0]) if spec.left else 0
        n_right = n_left if self_match else (len(spec.right[0]) if spec.right else 0)
        stats: dict[str, Any] = {"recordsLeft": n_left, "recordsRight": n_right}
        left_idx, right_idx = self._candidate_pairs(spec, n_left, n_right, stats, cancel)
        progress(0.3)
        pairs, compared = self._score(spec, left_idx, right_idx, cancel, progress)
        stats["comparisons"] = compared
        possible = n_left * (n_left - 1) // 2 if self_match else n_left * n_right
        stats["possiblePairs"] = possible
        stats["reductionPct"] = round(100.0 * (1 - compared / possible), 2) if possible else 0.0
        return MatchOutput(pairs, compared, stats)

    # ------------------------------------------------------------------ blocking
    def _candidate_pairs(
        self,
        spec: MatchSpec,
        n_left: int,
        n_right: int,
        stats: dict[str, Any],
        cancel: Callable[[], None],
    ) -> tuple[IntArray, IntArray]:
        self_match = spec.right is None
        if not spec.left_keys:
            possible = n_left * (n_left - 1) // 2 if self_match else n_left * n_right
            if possible > spec.full_compare_limit:
                raise BlockingRequiredError(
                    "too many records for an all-to-all comparison: add blocking keys",
                    {"pairs": possible, "limit": spec.full_compare_limit},
                )
            stats.update(fullComparison=True, blocks=1, largestBlock=n_left + (0 if self_match else n_right))
            stats.update(oversizedBlocks=0, oversized=[], pairsBeforeDedup=possible, recordsWithoutKey=0)
            if self_match:
                li, ri = np.triu_indices(n_left, k=1)
                return li.astype(np.int64), ri.astype(np.int64)
            li = np.repeat(np.arange(n_left, dtype=np.int64), n_right)
            ri = np.tile(np.arange(n_right, dtype=np.int64), n_left)
            return li, ri
        chunks_l: list[IntArray] = []
        chunks_r: list[IntArray] = []
        total = 0
        blocks = 0
        largest = 0
        oversized: list[dict[str, Any]] = []
        oversized_count = 0
        keyed_left = np.zeros(n_left, dtype=bool)
        keyed_right = np.zeros(n_right, dtype=bool)
        sort_left = self._sort_values(spec.left)
        sort_right = sort_left if self_match or spec.right is None else self._sort_values(spec.right)
        for k, label in enumerate(spec.key_labels):
            cancel()
            index: dict[str, tuple[list[int], list[int]]] = {}
            for i, key in enumerate(spec.left_keys[k]):
                if key:
                    index.setdefault(key, ([], []))[0].append(i)
                    keyed_left[i] = True
            if not self_match:
                assert spec.right_keys is not None
                for j, key in enumerate(spec.right_keys[k]):
                    if key:
                        index.setdefault(key, ([], []))[1].append(j)
                        keyed_right[j] = True
            for key in sorted(index):
                ls, rs = index[key]
                size = len(ls) if self_match else len(ls) + len(rs)
                if (self_match and len(ls) < 2) or (not self_match and (not ls or not rs)):
                    continue
                blocks += 1
                largest = max(largest, size)
                if size > spec.max_block_size:
                    oversized_count += 1
                    handled = "window" if spec.window else "skipped"
                    if len(oversized) < TOP_OVERSIZED or size > oversized[-1]["size"]:
                        oversized.append({"key": label, "value": key[:40], "size": size, "handled": handled})
                        oversized.sort(key=lambda o: (-int(o["size"]), str(o["value"])))
                        del oversized[TOP_OVERSIZED:]
                    if not spec.window:
                        continue
                    li, ri = self._window_pairs(ls, rs, sort_left, sort_right, spec.window, self_match)
                elif self_match:
                    arr = np.asarray(ls, dtype=np.int64)
                    a, b = np.triu_indices(len(arr), k=1)
                    li, ri = arr[a], arr[b]
                else:
                    la = np.asarray(ls, dtype=np.int64)
                    ra = np.asarray(rs, dtype=np.int64)
                    li, ri = np.repeat(la, len(ra)), np.tile(ra, len(la))
                total += len(li)
                if total > spec.max_pairs * 2:
                    raise TooManyPairsError(
                        "blocking produces too many candidate pairs: use narrower keys",
                        {"limit": spec.max_pairs},
                    )
                chunks_l.append(li)
                chunks_r.append(ri)
        stats.update(
            fullComparison=False,
            blocks=blocks,
            largestBlock=largest,
            oversizedBlocks=oversized_count,
            oversized=oversized,
            pairsBeforeDedup=total,
            recordsWithoutKey=int((~keyed_left).sum()) + (0 if self_match else int((~keyed_right).sum())),
        )
        if not chunks_l:
            return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
        left_all = np.concatenate(chunks_l)
        right_all = np.concatenate(chunks_r)
        if self_match:  # canonical order: smaller row index on the left
            left_all, right_all = np.minimum(left_all, right_all), np.maximum(left_all, right_all)
        width = np.int64(max(n_right, 1))
        codes = np.unique(left_all * width + right_all)  # dedupe + sort by (left, right)
        if len(codes) > spec.max_pairs:
            raise TooManyPairsError(
                "blocking produces too many candidate pairs: use narrower keys",
                {"pairs": len(codes), "limit": spec.max_pairs},
            )
        return codes // width, codes % width

    @staticmethod
    def _sort_values(columns: Sequence[Sequence[str]]) -> list[str]:
        n = len(columns[0]) if columns else 0
        return ["\x1f".join(col[i] for col in columns) for i in range(n)]

    @staticmethod
    def _window_pairs(
        ls: list[int],
        rs: list[int],
        sort_left: list[str],
        sort_right: list[str],
        window: int,
        self_match: bool,
    ) -> tuple[IntArray, IntArray]:
        """Sorted neighbourhood inside one oversized block: compare records within ``window``."""
        items = [(sort_left[i], 0, i) for i in ls]
        if not self_match:
            items += [(sort_right[j], 1, j) for j in rs]
        items.sort()
        out_l: list[int] = []
        out_r: list[int] = []
        for p, (_v, side_p, idx_p) in enumerate(items):
            for q in range(p + 1, min(p + window, len(items))):
                _w, side_q, idx_q = items[q]
                if self_match:
                    out_l.append(min(idx_p, idx_q))
                    out_r.append(max(idx_p, idx_q))
                elif side_p != side_q:
                    out_l.append(idx_p if side_p == 0 else idx_q)
                    out_r.append(idx_q if side_p == 0 else idx_p)
        return np.asarray(out_l, dtype=np.int64), np.asarray(out_r, dtype=np.int64)

    # ------------------------------------------------------------------ scoring
    def _score(
        self,
        spec: MatchSpec,
        left_idx: IntArray,
        right_idx: IntArray,
        cancel: Callable[[], None],
        progress: Callable[[float], None],
    ) -> tuple[list[ScoredPair], int]:
        right_cols = spec.left if spec.right is None else spec.right
        prepared = [_FieldArrays(f, spec.left[i], right_cols[i]) for i, f in enumerate(spec.fields)]
        kept: list[ScoredPair] = []
        total = len(left_idx)
        for start in range(0, total, SCORE_CHUNK):
            cancel()
            li = left_idx[start : start + SCORE_CHUNK]
            ri = right_idx[start : start + SCORE_CHUNK]
            results = [fa.similarities(li, ri) for fa in prepared]
            sims = [r[0] for r in results]
            present = [r[1] for r in results]
            keep = score_mask(spec.fields, sims, present, spec)
            for pos in np.flatnonzero(keep):
                kept.append(
                    ScoredPair(
                        int(li[pos]),
                        int(ri[pos]),
                        tuple(float(s[pos]) if p[pos] else None for s, p in zip(sims, present, strict=True)),
                    )
                )
            progress(0.3 + 0.6 * min(1.0, (start + len(li)) / max(total, 1)))
        return kept, total


class _FieldArrays:
    """Per-field arrays for vectorised comparison: codes for equality, floats for numbers."""

    def __init__(self, f: MatchField, left: Sequence[str], right: Sequence[str]) -> None:
        self.f = f
        self.left = np.asarray(left, dtype=object)
        self.right = np.asarray(right, dtype=object)
        self.left_present = np.fromiter((bool(v) for v in left), dtype=bool, count=len(left))
        self.right_present = np.fromiter((bool(v) for v in right), dtype=bool, count=len(right))
        codes: dict[str, int] = {}
        self.left_codes = np.fromiter((codes.setdefault(v, len(codes)) for v in left), np.int64, len(left))
        self.right_codes = np.fromiter((codes.setdefault(v, len(codes)) for v in right), np.int64, len(right))
        if f.comparator is Comparator.NUMERIC_TOLERANCE:
            self.left_num = np.fromiter((_num(v) for v in left), np.float64, len(left))
            self.right_num = np.fromiter((_num(v) for v in right), np.float64, len(right))

    def similarities(self, li: IntArray, ri: IntArray) -> tuple[FloatArray, NDArray[np.bool_]]:
        present = self.left_present[li] & self.right_present[ri]
        sims = np.zeros(len(li), dtype=np.float64)
        comparator = self.f.comparator
        scorer = _SCORERS.get(comparator)
        if scorer is not None:
            idx = np.flatnonzero(present)
            if len(idx):
                raw = process.cpdist(
                    self.left[li[idx]], self.right[ri[idx]], scorer=scorer, workers=-1, dtype=np.float64
                )
                sims[idx] = np.asarray(raw, dtype=np.float64) / 100.0
        elif comparator is Comparator.NUMERIC_TOLERANCE:
            a, b = self.left_num[li], self.right_num[ri]
            both = np.isfinite(a) & np.isfinite(b)
            equal_text = self.left_codes[li] == self.right_codes[ri]
            close = np.abs(np.where(both, a - b, 0.0)) <= self.f.tolerance + EPS
            sims = np.where(both, close, equal_text).astype(np.float64)
        else:
            sims = (self.left_codes[li] == self.right_codes[ri]).astype(np.float64)
        return np.where(present, sims, 0.0), present


def _num(value: str) -> float:
    n = parse_number(value) if value else None
    return np.nan if n is None else n


def score_mask(
    fields: Sequence[MatchField],
    sims: Sequence[FloatArray],
    present: Sequence[NDArray[np.bool_]],
    spec: MatchSpec,
) -> NDArray[np.bool_]:
    """Pairs the domain will classify Low or better (same arithmetic as ``score_pair``)."""
    n = len(sims[0]) if sims else 0
    num = np.zeros(n)
    den = np.zeros(n)
    rest_num = np.zeros(n)
    rest_den = np.zeros(n)
    conflict = np.zeros(n, dtype=bool)
    t = spec.thresholds
    for f, raw, pres in zip(fields, sims, present, strict=True):
        s = raw if f.field_threshold is None else np.where(raw * 100 < f.field_threshold - EPS, 0.0, raw)
        penal = (f.missing_policy or spec.default_missing) is MissingPolicy.PENALIZE
        w = f.weight
        num = np.where(pres, num + w * s, num)
        den = np.where(pres, den + w, den + w if penal else den)
        if f.conflict_policy is ConflictPolicy.CONFLICT_IF_DIFFERENT:
            hit = pres & (raw < 1.0)
            conflict |= hit
            counted = pres & ~hit
            rest_num = np.where(counted, rest_num + w * s, rest_num)
            rest_den = np.where(counted | (~pres & penal), rest_den + w, rest_den)
        else:
            rest_num = np.where(pres, rest_num + w * s, rest_num)
            rest_den = np.where(pres, rest_den + w, rest_den + w if penal else rest_den)
    with np.errstate(invalid="ignore", divide="ignore"):
        score = np.where(den > 0, 100.0 * num / np.where(den > 0, den, 1.0), 0.0)
        rest = np.where(rest_den > 0, 100.0 * rest_num / np.where(rest_den > 0, rest_den, 1.0), 0.0)
    return np.where(conflict, rest >= t.medium - EPS, score >= t.low - EPS)
