# Phase 0 Spikes (Evidence only — NOT production code)

These throw-away scripts produced the evidence cited in `docs/TECHNICAL_DECISIONS.md`
and `docs/EXCEL_PRESERVATION.md`. They are not part of the product and not part of the
automated test suite.

| Script | Question answered |
|---|---|
| `make_fixture.py` | Builds a feature-rich XLSX (RTL Arabic sheet, styles, formulas, merges, hidden rows/cols, freeze panes, DV, CF + x14 data bar, comment, hyperlink, image, sparkline, table, autofilter, chart, defined name, custom props) with XlsxWriter |
| `roundtrip_openpyxl.py` | What does a no-edit openpyxl load/save lose? |
| `surgical_patch.py` | Can we change specific cells while keeping every other zip part byte-identical? |
| `structural_ops_openpyxl.py` | Does openpyxl `delete_rows` shift formulas/merges/DV/CF/names? |
| `perf_indicative.py` | Indicative read speed/memory: openpyxl read-only vs lxml iterparse; RapidFuzz cdist |
| `full_load_memory.py` | Peak memory of a full openpyxl load |

Results: `out/spike_results.txt` (raw console output, generated 2026-11-30T23:10Z UTC).

## Reproduce

```bash
pip install --target /tmp/spikelib xlsxwriter==3.3.5 rapidfuzz==3.14.6
export PYTHONPATH=/tmp/spikelib      # openpyxl 3.1.5 + lxml were preinstalled
cd spikes/phase0 && mkdir -p out
python3 make_fixture.py out/fixture_features.xlsx
python3 roundtrip_openpyxl.py out/fixture_features.xlsx out/fixture_openpyxl_roundtrip.xlsx
python3 -W ignore surgical_patch.py out/fixture_features.xlsx out/fixture_patched.xlsx
python3 structural_ops_openpyxl.py
python3 perf_indicative.py all 100000
python3 full_load_memory.py out/perf_100000.xlsx
```

## Limits

- Environment: Linux, 2 vCPU, 1.9 GB RAM — **not** the reference machine.
- No Microsoft Excel or LibreOffice was available: patched files were only re-opened with openpyxl.
- Fixtures were produced by XlsxWriter, not by Excel; Excel-saved "golden" files are still required.
