"""Phase 0 spike: what does a plain openpyxl load/save round-trip lose?

Compares the OOXML package (zip parts) before and after openpyxl
`load_workbook(...); save(...)` with no edits at all.
"""
import hashlib
import re
import sys
import warnings
import zipfile

import openpyxl

SRC = sys.argv[1]
DST = sys.argv[2]


def parts(path):
    with zipfile.ZipFile(path) as z:
        return {i.filename: hashlib.sha256(z.read(i.filename)).hexdigest() for i in z.infolist()}


def read(path, name):
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8", "replace") if name in z.namelist() else ""


with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    wb = openpyxl.load_workbook(SRC)  # formulas kept (data_only=False)
    wb.save(DST)
    for w in caught:
        print("WARNING during load/save:", str(w.message)[:160])

a, b = parts(SRC), parts(DST)
print("\n== Parts present in original but MISSING after round-trip ==")
for n in sorted(set(a) - set(b)):
    print("  -", n)
print("\n== Parts ADDED by round-trip ==")
for n in sorted(set(b) - set(a)):
    print("  +", n)
print("\n== Parts present in both but bytes CHANGED ==")
for n in sorted(set(a) & set(b)):
    if a[n] != b[n]:
        print("  ~", n)
print("\n== Parts byte-identical ==")
print("  ", sum(1 for n in set(a) & set(b) if a[n] == b[n]), "of", len(a))

# Feature probes in sheet1 XML
s1a, s1b = read(SRC, "xl/worksheets/sheet1.xml"), read(DST, "xl/worksheets/sheet1.xml")
print("\n== Feature probes (sheet1) original -> roundtrip ==")
for label, pat in [
    ("x14 extLst (data bar 2010 / sparklines)", r"<extLst>|<x14:"),
    ("sparklineGroups", r"sparklineGroup"),
    ("conditionalFormatting", r"<conditionalFormatting"),
    ("dataValidation", r"<dataValidation "),
    ("mergeCell", r"<mergeCell "),
    ("pane (freeze)", r"<pane "),
    ("rightToLeft", r"rightToLeft=\"1\""),
    ("drawing rel (image)", r"<drawing "),
    ("legacyDrawing (comments VML)", r"<legacyDrawing "),
    ("hyperlink", r"<hyperlink "),
    ("hidden col", r"hidden=\"1\""),
]:
    print(f"  {label:42} {len(re.findall(pat, s1a)):3} -> {len(re.findall(pat, s1b)):3}")

wa = read(SRC, "xl/workbook.xml"); wbx = read(DST, "xl/workbook.xml")
print("\n  definedName:", len(re.findall("<definedName", wa)), "->", len(re.findall("<definedName", wbx)))
print("  custom props part:", "docProps/custom.xml" in a, "->", "docProps/custom.xml" in b)

# Data-level check: formulas still formulas?
wb2 = openpyxl.load_workbook(DST)
ws = wb2.worksheets[0]
print("\n  F2 formula after round-trip:", ws["F2"].value, "| D7:", ws["D7"].value)
wb3 = openpyxl.load_workbook(DST, data_only=True)
print("  F2 cached value after openpyxl save (data_only=True):", wb3.worksheets[0]["F2"].value)
