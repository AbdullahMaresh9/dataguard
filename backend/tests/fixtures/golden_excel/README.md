# Golden Excel fixtures (TESTING_STRATEGY.md §4.2)

Put workbooks **saved by Microsoft Excel** here: `.xlsx`, `.xlsm`, `.xls`, `.csv`. Anonymise real data first.
`tests/roundtrip/test_export_roundtrip.py` picks up every file in this folder automatically. Each file goes
through import → edit one cell → save → export → re-import, with these checks:

- the export is byte-identical to the saved version, and its manifest equals the version's manifest;
- every cell except the edited one reads back unchanged;
- the original and its vault copy keep their sha256.

The folder is empty in the repository. The project owner provides the files (≥ 15, including XLSM, XLS, Arabic
files, and exports from other systems, LibreOffice and Google Sheets). The same files are used for the manual
Excel protocol: see `docs/reports/EXCEL_VERIFICATION_PROTOCOL.md`.
