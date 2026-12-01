"""Phase 0 spike: surgical OOXML cell patch.

Change exactly ONE cell value inside one worksheet part, copy every other
zip part byte-for-byte, then verify:
  * the source file hash is unchanged (Test A analogue)
  * every non-target part is byte-identical
  * inside the target part only the target <c> element differs
  * the style index (s="...") of the target cell is retained (Test C analogue)
  * the formula cells are still formulas (Test I analogue)
  * openpyxl can still open the patched file

Limits of this spike: it does NOT prove Microsoft Excel opens the result
without a repair prompt (no Excel/LibreOffice available in the sandbox).
"""
import copy
import hashlib
import sys
import zipfile

from lxml import etree

import openpyxl

SRC, DST = sys.argv[1], sys.argv[2]
SHEET = "xl/worksheets/sheet1.xml"
TARGETS = {"B3": ("str", "أحمد محمد"),   # text cell, double space cleaned
           "D3": ("num", "260")}           # numeric cell with a custom style (money format)
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


src_hash_before = sha(SRC)

with zipfile.ZipFile(SRC) as zin:
    xml = zin.read(SHEET)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False)
    root = etree.fromstring(xml, parser)
    styles, before = {}, {}
    for ref, (kind, value) in TARGETS.items():
        cell = root.find(f".//{{{NS}}}c[@r='{ref}']")
        before[ref] = etree.tostring(cell).decode()
        styles[ref] = cell.get("s")
        for child in list(cell):          # drop old <v>/<is>/<f>; keep r and s attributes
            cell.remove(child)
        if kind == "str":
            cell.set("t", "inlineStr")    # avoids touching sharedStrings.xml
            is_ = etree.SubElement(cell, f"{{{NS}}}is")
            etree.SubElement(is_, f"{{{NS}}}t").text = value
        else:
            cell.attrib.pop("t", None)
            etree.SubElement(cell, f"{{{NS}}}v").text = value
    new_xml = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    with zipfile.ZipFile(DST + ".tmp", "w") as zout:
        for info in zin.infolist():  # preserve original part order and compression type
            data = new_xml if info.filename == SHEET else zin.read(info.filename)
            zout.writestr(info, data)

import os
os.replace(DST + ".tmp", DST)  # atomic promote (same directory)

# ---------- verification ----------
assert sha(SRC) == src_hash_before, "SOURCE FILE CHANGED!"
print("source hash unchanged:", src_hash_before[:16], "...")

with zipfile.ZipFile(SRC) as a, zipfile.ZipFile(DST) as b:
    assert a.namelist() == b.namelist(), "part list/order changed"
    changed = [n for n in a.namelist() if a.read(n) != b.read(n)]
    print("parts changed:", changed, "of", len(a.namelist()))
    ra = etree.fromstring(a.read(SHEET)); rb = etree.fromstring(b.read(SHEET))
    ca = {c.get("r"): etree.tostring(c) for c in ra.iter(f"{{{NS}}}c")}
    cb = {c.get("r"): etree.tostring(c) for c in rb.iter(f"{{{NS}}}c")}
    diff_cells = [r for r in ca if ca[r] != cb.get(r)]
    print("cells differing inside sheet part:", diff_cells)
    def non_data(r):
        return [etree.tostring(e) for e in r if e.tag != f"{{{NS}}}sheetData"]
    print("non-sheetData elements identical:", non_data(ra) == non_data(rb))

wb = openpyxl.load_workbook(DST)
ws = wb.worksheets[0]
print("openpyxl reopen OK; B3 =", repr(ws["B3"].value), "| D3 =", repr(ws["D3"].value), "| B2 (untouched) =", repr(ws["B2"].value))
patched = etree.fromstring(zipfile.ZipFile(DST).read(SHEET))
for ref in TARGETS:
    print(f"style index {ref}: before={styles[ref]} after={patched.find(f'.//{{{NS}}}c[@r={chr(39)}{ref}{chr(39)}]').get('s')}")
print("D3 number format after patch:", ws["D3"].number_format)
print("F3 still formula:", ws["F3"].value)
cached = openpyxl.load_workbook(DST, data_only=True).worksheets[0]["F3"].value
print("F3 cached value after patch (data_only):", cached, " <- STALE (should be 520 after recalculation)")
for ref, x in before.items():
    print("before", ref, x[:160])
