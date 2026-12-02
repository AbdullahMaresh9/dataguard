"""Produce the files for the manual Excel verification EV-01/02/03/05 (EXCEL_PRESERVATION.md §10).

Usage (from backend/):  .venv/bin/python ../scripts/make_ev_files.py [OUT_DIR] [SIGNED_XLSM]

The protocol and the result sheet are in docs/reports/EXCEL_PRESERVATION_VERIFICATION.md.

Each output is a real save of the application (import → cell_set → surgical patch → verification →
promotion), copied out of a throw-away workspace. Open every file in Excel 365 on Windows and
record the result in docs/reports/PHASE3_REPORT.md §EV:

* ``ev01_text_number_date.xlsx`` (from normal_students): B3 ← Arabic text (written as inlineStr),
  E3 ← 1234.5, F3 ← 2025-02-28. Expect: opens with **no** "We found a problem with some content"
  dialog; the three values display; RTL, freeze pane, widths and styles unchanged.
* ``ev02_recalc_on_load.xlsx`` (from formulas): Data!B2 ← 5. Expect: D2 shows 50, D6 shows 630 and
  Summary!B1 / B2 show 630 right after opening (fullCalcOnLoad="1"), not the stale 20 / 600.
* ``ev02_formula_overwritten.xlsx`` (from the Excel-like fixture with calcChain): D6 (=SUM) ← 999
  and B2 ← 11. Expect: no repair dialog although calcChain.xml was removed; D2 shows 22; D6 shows 999.
* EV-03, through the **export** (download copy of a verified export job):
  ``ev03_calcchain_removed.xlsx`` (handmade, Excel-like with calcChain.xml): D6 (=SUM) ← 999, so
  calcChain.xml, its relationship and its Override are removed. Expect: no repair dialog; D2:D4
  formulas intact (shared); D6 shows 999. ``ev03_calcchain_kept.xlsx``: only B2 ← 11 (an input of
  D2), calcChain.xml kept byte-identical. Expect: no repair dialog; D2 shows 22.
* EV-05 needs a **real** macro workbook saved by Excel (a generated vbaProject.bin is not a valid
  VBA project). Pass it as SIGNED_XLSM (ideally with a digitally signed VBA project): its first
  sheet's B2 is set to a text value, saved, and exported as ``ev05_macro_edited.xlsm``. Expect: opens
  as macro-enabled, the macros are listed and run, the signature is still reported as valid
  (Developer → Visual Basic → Tools → Digital Signature), and no repair dialog.
* The ``*_original.*`` copies are the unedited inputs, for side-by-side comparison.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))


def main() -> None:
    from app.application.use_cases.exports import ExportRequest
    from app.application.use_cases.files import UploadItem
    from app.application.use_cases.operations import CellSetItem, CellSetRequest
    from app.core.config import Settings
    from app.core.container import build_container
    from app.domain.entities.export import ExportTarget
    from app.domain.errors import ConfirmationRequiredError
    from app.domain.value_objects.cell import CellValue
    from tests.fixtures import factory

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "fixtures-out" / "ev"
    signed = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    out.mkdir(parents=True, exist_ok=True)

    def copy_input(src: Path) -> Any:
        def build(path: Path) -> Path:
            shutil.copyfile(src, path)
            return path

        return build

    # (name, builder, edits as (sheet index, row, col, value)); ev03/ev05 go through the export
    cases: list[tuple[str, Any, list[tuple[int, int, int, Any]]]] = [
        (
            "ev01_text_number_date",
            factory.normal_students,
            [
                (0, 3, 2, CellValue("s", "نص عربي معدل — Edited")),
                (0, 3, 5, CellValue("n", "1234.5")),
                (0, 3, 6, CellValue("d", "2025-02-28")),
            ],
        ),
        ("ev02_recalc_on_load", factory.formulas, [(0, 2, 2, CellValue("n", "5"))]),
        (
            "ev02_formula_overwritten",
            factory.handmade,
            [(0, 6, 4, CellValue("n", "999")), (0, 2, 2, CellValue("n", "11"))],
        ),
        ("ev03_calcchain_removed", factory.handmade, [(0, 6, 4, CellValue("n", "999"))]),
        ("ev03_calcchain_kept", factory.handmade, [(0, 2, 2, CellValue("n", "11"))]),
    ]
    if signed is not None:
        cases.append(("ev05_macro_edited", copy_input(signed), [(0, 2, 2, CellValue("s", "EV-05 edited"))]))
    else:
        print("EV-05 skipped: pass a macro workbook saved by Excel as the second argument")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        container = build_container(Settings(mode="test", data_dir=work / "data", web_dist_dir=None))
        try:
            for name, build, edits in cases:
                ext = ".xlsm" if name.startswith("ev05") else ".xlsx"
                src = build(work / f"{name}_original{ext}")
                shutil.copyfile(src, out / src.name)
                ws = container.workspaces.create(name).id
                up = container.files.upload(ws, [UploadItem(src.name, iter([src.read_bytes()]))])
                assert up.job is not None
                _wait(container, ws, up.job.id)
                fid = up.files[0].file.id
                sheets = container.files.worksheets(ws, fid)
                items = []
                for sheet_index, row, col, value in edits:
                    rec = container.files.rows(ws, sheets[sheet_index].id, row, row)[0]
                    items.append(CellSetItem(rec.uid, col, value))
                req = CellSetRequest(tuple(items), reason="EV verification file")
                try:
                    container.operations.cell_set(ws, req, container.files.workspace_revision(ws))
                except ConfirmationRequiredError as exc:
                    codes = tuple(sorted({r["code"] for r in exc.params["risks"]}))
                    req = CellSetRequest(tuple(items), reason=req.reason, acknowledged=codes)
                    container.operations.cell_set(ws, req, container.files.workspace_revision(ws))
                started = container.saves.start(ws, fid)
                _wait(container, ws, started.job.id)
                file = container.files.get(ws, fid)
                assert file.current_version is not None and file.current_version.version_no == 2
                if name.startswith(("ev03", "ev05")):  # Phase 8: the verified export, not the version
                    exp = container.exports.start(
                        ws, ExportRequest(fid, ext.lstrip("."), ExportTarget.DOWNLOAD, file_name=name)
                    )
                    _wait(container, ws, exp.job.id)
                    done = container.exports.get(ws, exp.export.id)
                    assert done.status.value == "completed", done.error
                    shutil.copyfile(container.exports.download(ws, done.id).path, out / f"{name}{ext}")
                    checks = ", ".join((done.verification or {}).get("checks", []))
                    print(f"wrote {out / (name + ext)} (export verified: {checks})")
                    continue
                saved = work / "data" / "workspaces" / ws / "versions" / fid / f"v0002{ext}"
                shutil.copyfile(saved, out / f"{name}{ext}")
                print(f"wrote {out / (name + ext)}")
        finally:
            container.close()


def _wait(container: object, ws: str, job_id: str) -> None:
    jobs = container._jobs  # type: ignore[attr-defined]
    while True:
        job = jobs.get(ws, job_id)
        if job.status.value in ("succeeded", "failed", "cancelled", "interrupted"):
            assert job.status.value == "succeeded", job.error
            return
        time.sleep(0.05)


if __name__ == "__main__":
    main()
