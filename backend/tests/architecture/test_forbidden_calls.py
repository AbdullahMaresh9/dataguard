"""ADR-007 / ADR-025: workbook IO must never go through Pandas or openpyxl.save()."""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"

FORBIDDEN = {
    r"\.to_excel\s*\(": "Pandas DataFrame.to_excel is not a workbook-saving method (Prompt M11)",
    r"\bread_excel\s*\(": "pandas.read_excel bypasses infrastructure/excel (ADR-009)",
    r"\bExcelWriter\b": "pandas.ExcelWriter is forbidden (ADR-025)",
}
OPENPYXL_SAVE = re.compile(r"\.save\s*\(")


def _sources() -> list[Path]:
    return sorted(p for p in APP.rglob("*.py") if "__pycache__" not in p.parts)


def test_no_pandas_workbook_io() -> None:
    hits = [
        f"{p.relative_to(APP)}:{i}: {msg}"
        for p in _sources()
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        for pat, msg in FORBIDDEN.items()
        if re.search(pat, line)
    ]
    assert not hits, "\n".join(hits)


# The single documented exception (EXCEL_PRESERVATION.md §7.4): XLS → XLSX conversion of the user's
# own read-only file, values only, with openpyxl write_only. Never used for an XLSX/XLSM/CSV source.
OPENPYXL_SAVE_ALLOWED = {"infrastructure/excel/xls_convert.py"}


def test_no_openpyxl_save_in_modules_that_import_openpyxl() -> None:
    hits = []
    for p in _sources():
        text = p.read_text(encoding="utf-8")
        rel = p.relative_to(APP).as_posix()
        if "openpyxl" in text and OPENPYXL_SAVE.search(text) and rel not in OPENPYXL_SAVE_ALLOWED:
            hits.append(rel)
    assert not hits, f"openpyxl .save() found in: {hits}"


def test_xls_converter_is_only_reached_from_the_xls_export_path() -> None:
    importers = sorted(
        p.relative_to(APP).as_posix()
        for p in _sources()
        if re.search(r"\bexcel\.xls_convert\b", p.read_text(encoding="utf-8")) and p.name != "xls_convert.py"
    )
    assert importers == ["infrastructure/excel/export_writer.py"], importers


# EXCEL_PRESERVATION.md §9: nothing in the app can run VBA or drive Excel.
COM_MODULES = ("win32com", "pythoncom", "pywintypes", "comtypes", "xlwings", "win32api", "pywinauto")


def test_no_com_or_automation_library_is_imported() -> None:
    pattern = re.compile(r"^\s*(?:import|from)\s+(" + "|".join(COM_MODULES) + r")\b", re.M)
    hits = [str(p.relative_to(APP)) for p in _sources() if pattern.search(p.read_text(encoding="utf-8"))]
    assert not hits, hits


def test_no_com_module_loaded_after_app_import() -> None:
    import subprocess
    import sys

    code = (
        "import sys, app.main, app.core.container, app.infrastructure.excel.export_writer;"
        f"bad=[m for m in sys.modules if m.split('.')[0] in {COM_MODULES!r}];"
        "print(','.join(bad))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=120
    )
    assert out.stdout.strip() == "", out.stdout


def test_scanner_actually_detects_violations() -> None:
    sample = "df.to_excel('x.xlsx')\nwb = pd.read_excel(p)\n"
    assert re.search(r"\.to_excel\s*\(", sample)
    assert re.search(r"\bread_excel\s*\(", sample)
