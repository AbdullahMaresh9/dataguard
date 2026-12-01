"""Phase 5 performance measurement (TESTING_STRATEGY.md §7): validation and cleaning runs on N rows.

Run from backend/:  .venv/bin/python ../scripts/perf_phase5.py 10000 100000 500000
Each size runs in its own process so peak RSS is per size. Prints a Markdown table.

Workload (6 columns, one sheet): a validation profile with 8 rules (required x2, name
completeness, phone, numeric range, unique on the id column, invisible chars + numeric precision
on every column), and two cleaning runs: the default profile (safe rules; the generated data is
clean, so this measures the scan) and a worst case where a regex rule changes every name cell
(proposal storage; capped at 200 000 stored proposals per run).
"""

from __future__ import annotations

import json
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))


def _peak_mb() -> int:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)


def _wait(container: object, ws: str, job_id: str) -> dict[str, object]:
    jobs = container._jobs  # type: ignore[attr-defined]
    while True:
        job = jobs.get(ws, job_id)
        if job.status.value in ("succeeded", "failed", "cancelled", "interrupted"):
            return {"status": job.status.value, "error": job.error, "result": job.result}
        time.sleep(0.05)


def measure(rows: int, work: Path) -> dict[str, object]:
    from app.application.use_cases.cleaning import CleaningRuleInput
    from app.application.use_cases.files import UploadItem
    from app.application.use_cases.validation import RuleInput
    from app.core.config import Settings
    from app.core.container import build_container
    from app.domain.entities.quality import (
        ColumnRef,
        Decisions,
        IssueFilter,
        ProposalFilter,
        RuleTarget,
        RunScope,
    )
    from app.domain.interfaces.ports import PageRequest
    from tests.fixtures import factory

    src = factory.normal_students(work / f"students_{rows}.xlsx", rows=rows)
    container = build_container(Settings(mode="test", data_dir=work / "data", web_dist_dir=None))
    try:
        ws = container.workspaces.create(f"perf {rows}").id

        def chunks() -> object:
            with src.open("rb") as fh:
                while chunk := fh.read(1024 * 1024):
                    yield chunk

        up = container.files.upload(ws, [UploadItem(src.name, chunks())])  # type: ignore[arg-type]
        assert up.job is not None
        assert _wait(container, ws, up.job.id)["status"] == "succeeded"
        fid = up.files[0].file.id
        sheet = container.files.worksheets(ws, fid)[0]
        peak_import = _peak_mb()

        def col(c: int) -> RuleTarget:
            return RuleTarget(None, ColumnRef(sheet.id, c))

        val = container.validation
        profile = val.create_profile(
            ws,
            "perf",
            None,
            False,
            [
                RuleInput("required", "column", col(1), {}, "critical"),
                RuleInput("required", "column", col(2), {}, "warning"),
                RuleInput("name_completeness", "column", col(2), {"minParts": 4}, "warning"),
                RuleInput("phone", "column", col(3), {}, "warning"),
                RuleInput("numeric_range", "column", col(5), {"min": 0, "max": 900}, "info"),
                RuleInput("unique", "column", col(1), {}, "critical"),
                RuleInput("invisible_chars", "sheet", RuleTarget(), {}, "info"),
                RuleInput("numeric_precision", "sheet", RuleTarget(), {}, "critical"),
            ],
        )
        t0 = time.perf_counter()
        run, job = val.start_run(ws, profile.id, RunScope((fid,)))
        done = _wait(container, ws, job.id)
        validation_s = time.perf_counter() - t0
        assert done["status"] == "succeeded", done
        vstats = val.get_run(ws, run.id).stats
        t1 = time.perf_counter()
        page = val.issues(ws, run.id, IssueFilter(), PageRequest(200, None))
        issues_page_ms = (time.perf_counter() - t1) * 1000
        peak_validation = _peak_mb()

        clean = container.cleaning
        default = clean.list_profiles(ws)[0]
        t2 = time.perf_counter()
        crun, cjob = clean.start_run(ws, default.id, RunScope((fid,)))
        assert _wait(container, ws, cjob.id)["status"] == "succeeded"
        clean_scan_s = time.perf_counter() - t2

        worst = clean.create_profile(
            ws,
            "worst",
            None,
            False,
            [
                CleaningRuleInput(
                    "custom_regex_replace", (col(2),), {"pattern": "^طالب", "replacement": "الطالب"}
                )
            ],
        )
        t3 = time.perf_counter()
        wrun, wjob = clean.start_run(ws, worst.id, RunScope((fid,)))
        assert _wait(container, ws, wjob.id)["status"] == "succeeded"
        clean_worst_s = time.perf_counter() - t3
        wstats = clean.get_run(ws, wrun.id).stats
        t4 = time.perf_counter()
        clean.proposals(ws, wrun.id, ProposalFilter(), PageRequest(200, None))
        proposals_page_ms = (time.perf_counter() - t4) * 1000
        t5 = time.perf_counter()
        clean.decide(ws, wrun.id, Decisions(approve_all=ProposalFilter()))
        approve_all_s = time.perf_counter() - t5
        rev = container.files.workspace_revision(ws)
        t6 = time.perf_counter()
        applied = clean.apply(ws, wrun.id, None, fid, (), rev)
        apply_s = time.perf_counter() - t6
        return {
            "rows": rows,
            "validation_s": round(validation_s, 1),
            "issues": vstats["issues"],
            "issues_page_ms": round(issues_page_ms),
            "clean_scan_s": round(clean_scan_s, 1),
            "clean_worst_s": round(clean_worst_s, 1),
            "proposals": wstats["proposals"],
            "stored": wstats["storedProposals"],
            "proposals_page_ms": round(proposals_page_ms),
            "approve_all_s": round(approve_all_s, 1),
            "apply_10k_s": round(apply_s, 1),
            "applied": applied.applied,
            "peakRSS_import_MB": peak_import,
            "peakRSS_validation_MB": peak_validation,
            "peakRSS_end_MB": _peak_mb(),
            "_pageItems": len(page.items),
            "_scan": crun.id != "",
        }
    finally:
        container.close()


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "--one":
        with tempfile.TemporaryDirectory(dir=Path.home() / ".cache") as tmp:
            print(json.dumps(measure(int(sys.argv[2]), Path(tmp))))
        return
    sizes = [int(a) for a in sys.argv[1:]] or [10_000, 100_000]
    results = []
    for n in sizes:
        out = subprocess.run(  # noqa: S603 - fixed argv: this interpreter + this script
            [sys.executable, __file__, "--one", str(n)],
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
