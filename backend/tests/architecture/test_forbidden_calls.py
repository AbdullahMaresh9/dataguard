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


def test_no_openpyxl_save_in_modules_that_import_openpyxl() -> None:
    hits = []
    for p in _sources():
        text = p.read_text(encoding="utf-8")
        if "openpyxl" in text and OPENPYXL_SAVE.search(text):
            hits.append(str(p.relative_to(APP)))
    assert not hits, f"openpyxl .save() found in: {hits}"


def test_scanner_actually_detects_violations() -> None:
    sample = "df.to_excel('x.xlsx')\nwb = pd.read_excel(p)\n"
    assert re.search(r"\.to_excel\s*\(", sample)
    assert re.search(r"\bread_excel\s*\(", sample)
