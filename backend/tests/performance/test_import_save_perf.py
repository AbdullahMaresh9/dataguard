"""Performance smoke (TESTING_STRATEGY.md §7) — 10k rows through the real API.

Thresholds are deliberately loose regression tripwires (about ten times the timings measured in the 2-vCPU
sandbox); the reference measurements for 10k/100k/500k come from ``scripts/perf_phase3.py`` and
are recorded in ``docs/reports/PHASE3_REPORT.md``. Acceptance targets wait for the reference
machine (Q-05, skipped by the project owner).
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.fixtures import factory
from tests.support import API, cell_set, create_ws, import_file, save, worksheets

pytestmark = pytest.mark.slow

ROWS = 10_000


def test_import_10k_then_save_1_and_1000_cells(client: TestClient, tmp_path: Path) -> None:
    src = factory.normal_students(tmp_path / "students_10k.xlsx", rows=ROWS)
    ws_id = create_ws(client)
    t0 = time.perf_counter()
    file = import_file(client, ws_id, src)
    import_s = time.perf_counter() - t0
    sheet = worksheets(client, file["id"])[0]
    assert sheet["recordCount"] == ROWS + 1  # every sheet row is a record, the header row included

    t1 = time.perf_counter()
    r = client.get(f"{API}/worksheets/{sheet['id']}/rows", params={"startRow": 5000, "endRow": 5199})
    first_block_ms = (time.perf_counter() - t1) * 1000
    assert r.status_code == 200 and len(r.json()["rows"]) == 200
    uids = [row["recordUid"] for row in r.json()["rows"]]

    assert cell_set(client, ws_id, [(uids[0], 2, {"t": "s", "raw": "one"})]).status_code == 200
    t2 = time.perf_counter()
    assert save(client, file["id"])["status"] == "succeeded"
    save1_s = time.perf_counter() - t2

    blocks = [
        client.get(f"{API}/worksheets/{sheet['id']}/rows", params={"startRow": s, "endRow": s + 499}).json()
        for s in (2, 502)
    ]
    many = [row["recordUid"] for b in blocks for row in b["rows"]][:1000]
    assert len(many) == 1000
    t3 = time.perf_counter()
    r = cell_set(client, ws_id, [(u, 2, {"t": "s", "raw": f"v{i}"}) for i, u in enumerate(many)])
    op_ms = (time.perf_counter() - t3) * 1000
    assert r.status_code == 200, r.text
    t4 = time.perf_counter()
    assert save(client, file["id"])["status"] == "succeeded"
    save1000_s = time.perf_counter() - t4

    print(
        f"\nperf 10k: import={import_s:.2f}s firstBlock={first_block_ms:.0f}ms save1={save1_s:.2f}s "
        f"cellSet1000={op_ms:.0f}ms save1000={save1000_s:.2f}s"
    )
    assert import_s < 30
    assert first_block_ms < 2000
    assert save1_s < 30
    assert op_ms < 10_000
    assert save1000_s < 40
