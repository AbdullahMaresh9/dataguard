# Phase 3 — first performance measurement (raw)

Environment: sandbox Linux, 2 vCPU, 1.9 GB RAM, Python 3.13 — **not the reference machine** (Q-05 skipped).
Command: `cd backend && .venv/bin/python ../scripts/perf_phase3.py 10000 100000 500000` (one process per size).
Workload: `normal_students` fixture (6 columns + a second sheet), import through `FileService`, one `cell_set`
in the middle row, one save (surgical patch + full verification + new manifest).

## Before optimisation (commit d925778 code)

| rows | fileMB | import_total_s | rows_per_s | save_s | peakRSS_MB |
|---|---|---|---|---|---|
| 10000 | 0.4 | 2.3 | 4437 | 3.61 | 144 |
| 100000 | 3.4 | 25.5 | 3926 | 41.31 | 255 |

## After optimisation (2026-12-01)

| rows | fileMB | generate_s | upload_probe_s | import_total_s | rows_per_s | cell_set_ms | save_s | dbMB | peakRSS_MB |
|---|---|---|---|---|---|---|---|---|---|
| 10000 | 0.4 | 0.5 | 0.04 | 2.2 | 4582 | 14 | 2.07 | 13.2 | 146 |
| 100000 | 3.4 | 5.2 | 0.05 | 18.3 | 5451 | 16 | 13.85 | 90.7 | 255 |
| 500000 | 17.1 | 24.5 | 0.11 | 99.2 | 5038 | 22 | 72.15 | 432.4 | 778* |

\* measured before the streaming zip write of the patched part; at 200k rows that change cut the save peak from 391 MB to 309 MB.

Save breakdown at 100k rows: verification ≈ 7–8 s (two scans: base + staged), new manifest ≈ 4 s, patch write ≈ 0.8 s.

Changes made:
- the scanner only receives `row` end events;
- rows outside the target set are fingerprinted, not decoded;
- the manifest-only inspection skips cell decoding;
- the patched part is streamed into the zip as zero-copy chunks.

10k API smoke (`tests/performance`): import 2.7 s, first 200-row block 33 ms, save of 1 cell 2.6 s, `cell_set` of 1,000 cells 1.4 s, save of 1,000 cells 3.1 s.
