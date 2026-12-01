"""Phase 6 performance measurement (TESTING_STRATEGY.md §7): duplicate detection on N rows.

Run from backend/:  .venv/bin/python ../scripts/perf_phase6.py 10000 100000 [--window]
(--window adds a run with a sorted-neighbourhood window of 20 per size; --two matches two sheets
of N rows each instead of one sheet with itself; one size + window: ``--one 500000 5 [--two]``.)
Each size runs in its own process so peak RSS is per size. Prints a Markdown table.

Workload: one sheet of N people (national id, four-part Arabic name, birth date, phone) in which
10% of the rows are planted near-duplicates of earlier rows (two name parts swapped, or heh → teh
marbuta; the id
missing in a third of them, the phone missing in half). A self-match profile with four fields
(id: identifier, primary, conflict-if-different · name: token_sort, primary · birth date:
date_equal · phone: identifier) and no explicit blocking keys, so the automatic keys derived from
the primary fields are used (id exact, name first token, name last token). With `window` set,
oversized blocks are compared inside a sorted-neighbourhood window instead of being skipped.
Recall = planted pairs found at Medium or above / planted pairs (a pair whose id is missing has
coverage below 0.6 and is capped at Low by design, ADR-020); recall_any counts every class.
"""

from __future__ import annotations

import datetime as dt
import json
import random
import resource
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

FIRST = [
    "محمد",
    "احمد",
    "علي",
    "خالد",
    "سالم",
    "سعيد",
    "يوسف",
    "عمر",
    "حسن",
    "حسين",
    "عبدالله",
    "عبدالرحمن",
    "صالح",
    "ناصر",
    "فهد",
    "ماجد",
    "طارق",
    "وليد",
    "هشام",
    "جمال",
    "كمال",
    "عادل",
    "فيصل",
    "منصور",
    "ياسر",
    "عماد",
    "مازن",
    "رامي",
    "نبيل",
    "شكري",
    "فاطمه",
    "مريم",
    "خديجه",
    "عائشه",
    "زينب",
    "نور",
    "هدى",
    "امل",
    "سميره",
    "ليلى",
    "رحاب",
    "منى",
    "سلوى",
    "ابتسام",
    "اسماء",
    "رنا",
]
FAMILY = [
    "الحميري",
    "العولقي",
    "باوزير",
    "اليافعي",
    "الكثيري",
    "الصبيحي",
    "العدني",
    "المحضار",
    "الشعيبي",
    "البيضاني",
    "الحبشي",
    "باعباد",
    "السقاف",
    "العمودي",
    "بافقيه",
    "الجفري",
    "الزبيدي",
    "الحضرمي",
    "باشراحيل",
    "بامطرف",
    "المرقشي",
    "الردفاني",
    "الضالعي",
    "اللحجي",
    "الشبوي",
    "المهري",
    "الكلدي",
    "بامحرز",
    "باحاج",
]


def _peak_mb() -> int:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)


def _wait(container: object, ws: str, job_id: str) -> dict[str, object]:
    jobs = container._jobs  # type: ignore[attr-defined]
    while True:
        job = jobs.get(ws, job_id)
        if job.status.value in ("succeeded", "failed", "cancelled", "interrupted"):
            return {"status": job.status.value, "error": job.error, "result": job.result}
        time.sleep(0.05)


HEADER = ["الرقم الوطني", "الاسم", "تاريخ الميلاد", "الهاتف"]
Person = tuple[str, str, dt.date, str]


def _new_person(rng: random.Random, n: int) -> Person:
    return (
        str(1_000_000 + n),
        f"{rng.choice(FIRST)} {rng.choice(FIRST)} {rng.choice(FIRST)} {rng.choice(FAMILY)}",
        dt.date(1960, 1, 1) + dt.timedelta(days=rng.randrange(18_000)),
        f"7{rng.choice('1378')}{rng.randrange(10**7):07d}",
    )


def _noisy(rng: random.Random, p: Person) -> Person:
    nid, name, born, phone = p
    parts = name.split(" ")
    if rng.random() < 0.5:
        parts[1], parts[2] = parts[2], parts[1]
    else:
        parts = [x.replace("\u0647", "\u0629") for x in parts]
    return (nid if rng.random() > 0.33 else "", " ".join(parts), born, phone if rng.random() > 0.5 else "")


def make_people(path: Path, rows: int, two_sheets: bool, seed: int = 6) -> set[tuple[int, int]]:
    """Writes the workbook; returns the planted pairs as (row, row): (earlier, later) in one sheet,
    (source row, target row) with two sheets (target = noisy copies of 60% of the source rows,
    shuffled, plus 40% other people)."""
    from openpyxl import Workbook

    rng = random.Random(seed)  # noqa: S311 - reproducible test data
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("الأشخاص")
    ws.append(HEADER)
    people: list[Person] = []
    truth: set[tuple[int, int]] = set()
    for i in range(rows):
        if not two_sheets and i > 10 and rng.random() < 0.10:
            j = rng.randrange(i - 1)
            row = _noisy(rng, people[j])
            truth.add((j + 2, i + 2))
        else:
            row = _new_person(rng, i)
        people.append(row)
        ws.append([v if v != "" else None for v in row])
    if two_sheets:
        target: list[tuple[int | None, Person]] = [
            (i, _noisy(rng, p)) for i, p in enumerate(people) if rng.random() < 0.6
        ]
        target += [(None, _new_person(rng, rows + k)) for k in range(rows - len(target))]
        rng.shuffle(target)
        ws2 = wb.create_sheet("السجل")
        ws2.append(HEADER)
        for r, (src, row) in enumerate(target):
            if src is not None:
                truth.add((src + 2, r + 2))
            ws2.append([v if v != "" else None for v in row])
    wb.save(path)
    return truth


def measure(rows: int, window: int | None, two_sheets: bool, work: Path) -> dict[str, object]:
    from app.application.use_cases.files import UploadItem
    from app.core.config import Settings
    from app.core.container import build_container
    from app.domain.entities.matching import GroupFilter, ProfileInput
    from app.domain.interfaces.ports import PageRequest
    from app.domain.rules.matching import (
        Blocking,
        Comparator,
        ConflictPolicy,
        FieldRole,
        MatchField,
    )

    src = work / f"people_{rows}.xlsx"
    truth = make_people(src, rows, two_sheets)
    container = build_container(Settings(mode="test", data_dir=work / "data", web_dist_dir=None))
    try:
        ws = container.workspaces.create(f"perf {rows}").id

        def chunks() -> object:
            with src.open("rb") as fh:
                while chunk := fh.read(1024 * 1024):
                    yield chunk

        t_imp = time.perf_counter()
        up = container.files.upload(ws, [UploadItem(src.name, chunks())])  # type: ignore[arg-type]
        assert up.job is not None
        assert _wait(container, ws, up.job.id)["status"] == "succeeded"
        import_s = time.perf_counter() - t_imp
        sheets = container.files.worksheets(ws, up.files[0].file.id)
        sheet = sheets[0]
        peak_import = _peak_mb()

        svc = container.matching
        profile = svc.create_profile(
            ws,
            ProfileInput(
                "perf",
                None,
                sheet.id,
                sheets[1].id if two_sheets else None,
                (
                    MatchField(
                        1,
                        1,
                        Comparator.IDENTIFIER,
                        3,
                        FieldRole.PRIMARY,
                        conflict_policy=ConflictPolicy.CONFLICT_IF_DIFFERENT,
                    ),
                    MatchField(2, 2, Comparator.TOKEN_SORT, 2, FieldRole.PRIMARY),
                    MatchField(3, 3, Comparator.DATE_EQUAL, 1),
                    MatchField(4, 4, Comparator.IDENTIFIER, 1),
                ),
                blocking=Blocking(window=window),
            ),
        )
        t0 = time.perf_counter()
        run, job = svc.start_run(ws, profile.id)
        done = _wait(container, ws, job.id)
        match_s = time.perf_counter() - t0
        assert done["status"] == "succeeded", done
        stats = svc.get_run(ws, run.id).stats
        peak_match = _peak_mb()

        t1 = time.perf_counter()
        first = svc.list_groups(ws, run.id, GroupFilter(), PageRequest(100, None))
        page_ms = (time.perf_counter() - t1) * 1000
        db = next((work / "data").rglob("workspace.db"))
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
            rows_cls = con.execute(
                "SELECT left_row, right_row, classification FROM match_candidates WHERE run_id = ?",
                (run.id,),
            ).fetchall()

        def canon(a: int, b: int) -> tuple[int, int]:
            return (a, b) if two_sheets else (min(a, b), max(a, b))

        found = {canon(a, b) for a, b, c in rows_cls if c in ("exact", "high", "medium")}
        found_any = {canon(a, b) for a, b, _ in rows_cls}
        hit = len(truth & found)
        by_class = stats.get("byClassification", {})
        return {
            "rows": f"{rows}x{rows}" if two_sheets else rows,
            "window": window if window is not None else "-",
            "import_s": round(import_s, 1),
            "possible_pairs": stats["possiblePairs"],
            "comparisons": stats["comparisons"],
            "reduction_pct": stats["reductionPct"],
            "blocks": stats["blocks"],
            "largest_block": stats["largestBlock"],
            "oversized": stats["oversizedBlocks"],
            "match_s": round(match_s, 1),
            "candidates": stats["candidates"],
            "groups": stats["groups"],
            "conflicting": by_class.get("conflicting", 0),
            "planted": len(truth),
            "recall_medium_plus": round(hit / max(1, len(truth)), 3),
            "recall_any": round(len(truth & found_any) / max(1, len(truth)), 3),
            "page_ms": round(page_ms),
            "peakRSS_import_MB": peak_import,
            "peakRSS_match_MB": peak_match,
            "_items": len(first.items),
        }
    finally:
        container.close()


def main() -> None:
    two = "--two" in sys.argv
    if len(sys.argv) > 3 and sys.argv[1] == "--one":
        window = int(sys.argv[3]) or None
        with tempfile.TemporaryDirectory(dir=Path.home() / ".cache") as tmp:
            print(json.dumps(measure(int(sys.argv[2]), window, two, Path(tmp))))
        return
    sizes = [int(a) for a in sys.argv[1:] if not a.startswith("--")] or [10_000, 100_000]
    windows = [0, 20] if "--window" in sys.argv else [0]
    results = []
    for n in sizes:
        for w in windows:
            out = subprocess.run(  # noqa: S603 - fixed argv: this interpreter + this script
                [sys.executable, __file__, "--one", str(n), str(w), *(["--two"] if two else [])],
                cwd=BACKEND,
                capture_output=True,
                text=True,
                check=False,
            )
            if out.returncode != 0:
                print(out.stderr[-2000:], file=sys.stderr)
                continue
            results.append(json.loads(out.stdout.strip().splitlines()[-1]))
    keys = [k for k in (results[0] if results else {}) if not k.startswith("_")]
    print("| " + " | ".join(keys) + " |")
    print("|" + "---|" * len(keys))
    for r in results:
        print("| " + " | ".join(str(r[k]) for k in keys) + " |")


if __name__ == "__main__":
    main()
