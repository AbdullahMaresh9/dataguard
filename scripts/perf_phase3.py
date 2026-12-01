"""Phase 3 performance measurement (TESTING_STRATEGY.md §7): import N rows, edit one cell, save.

Run from backend/:  .venv/bin/python ../scripts/perf_phase3.py 10000 100000 500000
Each size runs in its own process so peak RSS is per size. Prints a Markdown table.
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
    from app.application.use_cases.files import UploadItem
    from app.application.use_cases.operations import CellSetItem, CellSetRequest
    from app.core.config import Settings
    from app.core.container import build_container
    from app.domain.value_objects.cell import CellValue
    from tests.fixtures import factory

    t0 = time.perf_counter()
    src = factory.normal_students(work / f"students_{rows}.xlsx", rows=rows)
    gen_s = time.perf_counter() - t0
    peak_gen = _peak_mb()
    container = build_container(Settings(mode="test", data_dir=work / "data", web_dist_dir=None))
    try:
        ws = container.workspaces.create(f"perf {rows}").id

        def chunks() -> object:
            with src.open("rb") as fh:
                while chunk := fh.read(1024 * 1024):
                    yield chunk

        t1 = time.perf_counter()
        up = container.files.upload(ws, [UploadItem(src.name, chunks())])  # type: ignore[arg-type]
        upload_s = time.perf_counter() - t1
        assert up.job is not None
        job = _wait(container, ws, up.job.id)
        import_s = time.perf_counter() - t1
        assert job["status"] == "succeeded", job
        peak_import = _peak_mb()
        fid = up.files[0].file.id
        sheet = container.files.worksheets(ws, fid)[0]
        rec = container.files.rows(ws, sheet.id, rows // 2, rows // 2)[0]
        rev = container.files.workspace_revision(ws)
        t2 = time.perf_counter()
        container.operations.cell_set(
            ws, CellSetRequest((CellSetItem(rec.uid, 2, CellValue("s", "قياس الأداء")),)), rev
        )
        op_s = time.perf_counter() - t2
        t3 = time.perf_counter()
        started = container.saves.start(ws, fid)
        saved = _wait(container, ws, started.job.id)
        save_s = time.perf_counter() - t3
        assert saved["status"] == "succeeded", saved
        db = work / "data" / "workspaces" / ws / "workspace.db"
        return {
            "rows": rows,
            "fileMB": round(src.stat().st_size / 1e6, 1),
            "generate_s": round(gen_s, 1),
            "upload_probe_s": round(upload_s, 2),
            "import_total_s": round(import_s, 1),
            "rows_per_s": int(rows / import_s),
            "cell_set_ms": round(op_s * 1000),
            "save_s": round(save_s, 2),
            "dbMB": round(sum(p.stat().st_size for p in db.parent.glob("workspace.db*")) / 1e6, 1),
            "peakRSS_gen_MB": peak_gen,
            "peakRSS_import_MB": peak_import,
            "peakRSS_save_MB": _peak_mb(),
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
    keys = list(results[0]) if results else []
    print("| " + " | ".join(keys) + " |")
    print("|" + "---|" * len(keys))
    for r in results:
        print("| " + " | ".join(str(r[k]) for k in keys) + " |")


if __name__ == "__main__":
    main()
