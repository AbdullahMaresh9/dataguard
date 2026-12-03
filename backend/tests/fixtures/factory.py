"""Deterministic test fixtures (TESTING_STRATEGY.md §4.1).

Generated with XlsxWriter (dev-only, ADR-038) or hand-written OOXML for constructs XlsxWriter does
not emit (shared formulas, inline strings, calcChain, ``mc:Ignorable``/``x14ac`` like Excel).
``scripts/gen_fixtures.py`` writes all of them to a folder; tests call the builders directly.
"""

from __future__ import annotations

import datetime as dt
import io
import zipfile
from collections.abc import Callable
from pathlib import Path

import xlsxwriter

from tests.fixtures.xls_builder import legacy_students

FIXED = dt.datetime(2026, 1, 1, 12, 0, 0)

STUDENTS = [
    ("1001", "أحمد محمد علي حسن", "0771234567", "الحاسوب", 1250.5, dt.date(2024, 1, 15)),
    ("1002", "فاطمة عبد الله صالح", "0772345678", "الهندسة", 980.0, dt.date(2024, 2, 1)),
    ("1003", "إبراهيم خالد أحمد", "0773456789", "الطب", 1500.0, dt.date(2024, 3, 10)),
    ("1004", "آمنة سعيد ناصر", "0774567890", "الحاسوب", 0.0, dt.date(2024, 4, 5)),
    ("1005", "عبد الرحمن يحيى", "0775678901", "التجارة", 760.25, dt.date(2024, 5, 20)),
]
HEADERS = ["الرقم", "الاسم", "الهاتف", "القسم", "المبلغ", "التاريخ"]


def _wb(path: Path, **options: object) -> xlsxwriter.Workbook:
    wb = xlsxwriter.Workbook(str(path), {"strings_to_numbers": False, **options})
    wb.set_properties({"created": FIXED, "author": "DataGuard fixtures"})
    return wb


def normal_students(path: Path, rows: int | None = None) -> Path:
    # Large generated files stream rows to disk (inline strings) to keep memory flat.
    wb = _wb(path, constant_memory=True) if rows is not None and rows > 50_000 else _wb(path)
    ws = wb.add_worksheet("الطلاب")
    ws.right_to_left()
    head = wb.add_format({"bold": True, "bg_color": "#DDEBF7", "border": 1})
    money = wb.add_format({"num_format": "#,##0.00", "border": 1})
    date = wb.add_format({"num_format": "yyyy-mm-dd"})
    text = wb.add_format({"num_format": "@"})
    ws.write_row(0, 0, HEADERS, head)
    ws.set_column(1, 1, 30)
    ws.freeze_panes(1, 0)
    data = STUDENTS if rows is None else [
        (str(100000 + i), f"طالب رقم {i}", f"077{i:07d}", ("الحاسوب", "الطب", "الهندسة")[i % 3], float(i % 997), dt.date(2024, 1, 1) + dt.timedelta(days=i % 365))
        for i in range(rows)
    ]  # fmt: skip
    for r, (sid, name, phone, dept, amount, day) in enumerate(data, start=1):
        ws.write_string(r, 0, sid, text)
        ws.write_string(r, 1, name)
        ws.write_string(r, 2, phone, text)
        ws.write_string(r, 3, dept)
        ws.write_number(r, 4, amount, money)
        ws.write_datetime(r, 5, dt.datetime.combine(day, dt.time()), date)
    other = wb.add_worksheet("ملاحظات")
    other.write(0, 0, "ورقة ثانية لا تُعدل")
    other.write(1, 0, 42)
    wb.close()
    return path


# Phase 5 (cleaning/validation acceptance data). Row numbers in the comments are Excel rows.
QUALITY_HEADERS = ["الرقم", "الاسم", "البريد", "الهاتف", "العمر", "القسم"]
QUALITY_ROWS: list[tuple[str, str, str, str, object, str]] = [
    ("1001", "أحمد محمد علي حسن", "a@x.com", "0771234567", 20, "الحاسوب"),  # 2: clean
    ("1002", "  فاطمة   عبد الله صالح ناصر ", "f@x.com", "0772345678", 21, "الطب"),  # 3: spaces (AC-05)
    ("1003", "خالد\u200b أحمد", "bad-email", "12", 22, ""),  # 4: ZWSP, short name, email, phone, empty
    ("1004", "إبراهيم سعيد ناصر علي", "i@x.com ", "0774567890", 230, "الحاسوب"),  # 5: email spaces, age
    ("1005", "عبد الرحمن يحيى", "", "0775678901", "19", "التجارة"),  # 6: short (2 parts), empty, text age
    ("1001", "مـحـمـد صالح علي حسن", "m@x.com", "0776789012", 25, "الطب"),  # 7: tatweel, duplicate id
]


def dirty_quality(path: Path) -> Path:
    wb = _wb(path)
    ws = wb.add_worksheet("البيانات")
    ws.right_to_left()
    text = wb.add_format({"num_format": "@"})
    ws.write_row(0, 0, QUALITY_HEADERS)
    for r, row in enumerate(QUALITY_ROWS, start=1):
        for c, value in enumerate(row):
            if value == "":
                continue  # a really empty cell
            if isinstance(value, int):
                ws.write_number(r, c, value)
            else:
                ws.write_string(r, c, str(value), text if c in (0, 3) else None)
    wb.close()
    return path


def formulas(path: Path) -> Path:
    wb = _wb(path)
    ws = wb.add_worksheet("Data")
    ws.write_row(0, 0, ["Item", "Qty", "Price", "Total"])
    for r in range(1, 5):
        ws.write_string(r, 0, f"Item {r}")
        ws.write_number(r, 1, r * 2)
        ws.write_number(r, 2, 10 * r)
        ws.write_formula(r, 3, f"=B{r + 1}*C{r + 1}", None, r * 2 * 10 * r)
    ws.write_formula(5, 3, "=SUM(D2:D5)", None, 600)
    ws.write_array_formula(6, 1, 6, 2, "{=TRANSPOSE(B2:B3)}")
    wb.define_name("Totals", "=Data!$D$2:$D$5")
    s2 = wb.add_worksheet("Summary")
    s2.write_string(0, 0, "Grand total")
    s2.write_formula(0, 1, "=Data!D6", None, 600)
    s2.write_formula(1, 1, "=SUM(Totals)", None, 600)
    wb.close()
    return path


def merged_hidden(path: Path) -> Path:
    wb = _wb(path)
    ws = wb.add_worksheet("Sheet1")
    fmt = wb.add_format({"align": "center", "bold": True})
    ws.merge_range("A1:C1", "عنوان مدمج", fmt)
    ws.write_row(1, 0, ["A", "B", "C"])
    for r in range(2, 8):
        ws.write_row(r, 0, [f"a{r}", f"b{r}", r])
    ws.set_row(4, 30)
    ws.set_row(5, None, None, {"hidden": True})
    ws.set_column("B:B", 25, None, {"hidden": True})
    wb.close()
    return path


def tables_filters(path: Path) -> Path:
    wb = _wb(path)
    ws = wb.add_worksheet("T")
    ws.add_table("A1:C6", {"name": "Students", "columns": [{"header": "Id"}, {"header": "Name"}, {"header": "Score"}],
                           "data": [[f"S{i}", f"Name {i}", i * 10] for i in range(1, 6)]})  # fmt: skip
    ws.data_validation("C2:C6", {"validate": "integer", "criteria": "between", "minimum": 0, "maximum": 100})
    ws.conditional_format(
        "C2:C6", {"type": "cell", "criteria": ">", "value": 30, "format": wb.add_format({"bold": True})}
    )
    ws.conditional_format("C2:C6", {"type": "data_bar", "data_bar_2010": True})
    ws2 = wb.add_worksheet("F")
    ws2.write_row(0, 0, ["k", "v"])
    for r in range(1, 5):
        ws2.write_row(r, 0, [f"k{r}", r])
    ws2.autofilter("A1:B5")
    ws2.protect()
    wb.close()
    return path


def unsupported_features(path: Path) -> Path:
    wb = _wb(path)
    ws = wb.add_worksheet("S")
    ws.write_row(0, 0, ["Name", "Q1", "Q2", "Q3"])
    for r in range(1, 4):
        ws.write_row(r, 0, [f"N{r}", r, r * 2, r * 3])
    ws.write_comment("A2", "تعليق")
    ws.add_sparkline("E2", {"range": "S!B2:D2"})
    chart = wb.add_chart({"type": "column"})
    chart.add_series({"values": "=S!$B$2:$B$4"})
    ws.insert_chart("G2", chart)
    ws.write_url("A5", "https://example.invalid/", string="link")
    wb.close()
    return path


def long_numbers(path: Path) -> Path:
    wb = _wb(path)
    ws = wb.add_worksheet("N")
    ws.write_row(0, 0, ["id_text", "id_number", "zero_vs_empty"])
    ws.write_string(1, 0, "12345678901234567890")
    ws.write_number(1, 1, 12345678901234567890)
    ws.write_number(1, 2, 0)
    ws.write_string(2, 0, "00012345")
    ws.write_number(2, 1, 1.5)
    wb.close()
    return path


def dates_1904(path: Path) -> Path:
    wb = _wb(path, date_1904=True)
    ws = wb.add_worksheet("D")
    fmt = wb.add_format({"num_format": "dd/mm/yyyy"})
    ws.write_row(0, 0, ["label", "date"])
    ws.write_string(1, 0, "start")
    ws.write_datetime(1, 1, dt.datetime(2024, 3, 1), fmt)
    wb.close()
    return path


def macro_xlsm(path: Path, tmp: Path) -> Path:
    vba = tmp / "vbaProject.bin"
    vba.write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 504 + b"fake-vba-project-for-tests")
    wb = _wb(path)
    ws = wb.add_worksheet("M")
    ws.write_row(0, 0, ["a", "b"])
    ws.write_row(1, 0, ["x", 1])
    wb.add_vba_project(str(vba))
    wb.close()
    return path


def with_vba_signature(src: Path, path: Path) -> Path:
    """``src`` (an XLSM) plus a VBA signature part wired as Excel does (EXCEL_PRESERVATION.md §9)."""
    with zipfile.ZipFile(src) as zf:
        parts: dict[str, str | bytes] = {n: zf.read(n) for n in zf.namelist()}
    ct = parts["[Content_Types].xml"]
    assert isinstance(ct, bytes)
    parts["[Content_Types].xml"] = ct.replace(
        b"</Types>",
        b'<Override PartName="/xl/vbaProjectSignature.bin" '
        b'ContentType="application/vnd.ms-office.vbaProjectSignature"/></Types>',
    )
    parts["xl/_rels/vbaProject.bin.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.microsoft.com/office/2006/relationships/vbaProjectSignature"'
        ' Target="vbaProjectSignature.bin"/></Relationships>'
    )
    parts["xl/vbaProjectSignature.bin"] = b"\x01\x00\x00\x00" + b"fake-pkcs7-signature-for-tests" * 8
    return write_package(path, parts)


# ------------------------------------------------------------------ hand-written Excel-like package
_CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/><Override PartName="/xl/calcChain.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.calcChain+xml"/></Types>"""
_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>"""
_WB_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/calcChain" Target="calcChain.xml"/></Relationships>"""
_WORKBOOK = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="x15 xr xr6 xr10 xr2" xmlns:x15="http://schemas.microsoft.com/office/spreadsheetml/2010/11/main" xmlns:xr="http://schemas.microsoft.com/office/spreadsheetml/2014/revision" xmlns:xr6="http://schemas.microsoft.com/office/spreadsheetml/2016/revision6" xmlns:xr10="http://schemas.microsoft.com/office/spreadsheetml/2016/revision10" xmlns:xr2="http://schemas.microsoft.com/office/spreadsheetml/2015/revision2"><fileVersion appName="xl" lastEdited="7" lowestEdited="7" rupBuild="27425"/><workbookPr defaultThemeVersion="166925"/><bookViews><workbookView xWindow="-120" yWindow="-120" windowWidth="29040" windowHeight="15840" xr2:uid="{00000000-000D-0000-FFFF-FFFF00000000}"/></bookViews><sheets><sheet name="Excel" sheetId="1" r:id="rId1"/></sheets><calcPr calcId="191029"/></workbook>"""
_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><numFmts count="1"><numFmt numFmtId="164" formatCode="#,##0.00"/></numFmts><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs></styleSheet>"""
_SST = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="4" uniqueCount="4"><si><t>Name</t></si><si><t>Amount</t></si><si><r><rPr><b/></rPr><t>Rich</t></r><r><t xml:space="preserve"> text</t></r></si><si><t>Total</t></si></sst>"""
_SHEET = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="x14ac xr xr2 xr3" xmlns:x14ac="http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac" xmlns:xr="http://schemas.microsoft.com/office/spreadsheetml/2014/revision" xmlns:xr2="http://schemas.microsoft.com/office/spreadsheetml/2015/revision2" xmlns:xr3="http://schemas.microsoft.com/office/spreadsheetml/2016/revision3" xr:uid="{00000000-0001-0000-0000-000000000000}"><dimension ref="A1:D6"/><sheetViews><sheetView tabSelected="1" workbookViewId="0"/></sheetViews><sheetFormatPr defaultRowHeight="15" x14ac:dyDescent="0.25"/><cols><col min="2" max="2" width="12" style="1" customWidth="1"/></cols><sheetData><row r="1" spans="1:4" x14ac:dyDescent="0.25"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="inlineStr"><is><t>Inline</t></is></c><c r="D1" t="s"><v>3</v></c></row><row r="2" spans="1:4" x14ac:dyDescent="0.25"><c r="A2" t="s"><v>2</v></c><c r="B2" s="1"><v>10.5</v></c><c r="C2" s="2"><v>45000</v></c><c r="D2"><f t="shared" ref="D2:D4" si="0">B2*2</f><v>21</v></c></row><row r="3" spans="1:4" x14ac:dyDescent="0.25"><c r="A3" t="inlineStr"><is><t xml:space="preserve"> padded </t></is></c><c r="B3" s="1"><v>20</v></c><c r="D3"><f t="shared" si="0"/><v>40</v></c></row><row r="4" spans="1:4" x14ac:dyDescent="0.25"><c r="A4" t="b"><v>1</v></c><c r="B4" s="1"><v>30</v></c><c r="D4"><f t="shared" si="0"/><v>60</v></c></row><row r="6" spans="1:4" ht="20" customHeight="1" x14ac:dyDescent="0.25"><c r="A6" t="e"><v>#N/A</v></c><c r="B6" s="1"/><c r="D6"><f>SUM(D2:D4)</f><v>121</v></c></row></sheetData><pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/></worksheet>"""
_CALC = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<calcChain xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><c r="D2" i="1"/><c r="D3"/><c r="D4"/><c r="D6"/></calcChain>"""


def write_package(path: Path, parts: dict[str, str | bytes]) -> Path:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data.encode() if isinstance(data, str) else data)
    path.write_bytes(buf.getvalue())
    return path


def handmade_parts() -> dict[str, str | bytes]:
    return {
        "[Content_Types].xml": _CT,
        "_rels/.rels": _RELS,
        "xl/workbook.xml": _WORKBOOK,
        "xl/_rels/workbook.xml.rels": _WB_RELS,
        "xl/worksheets/sheet1.xml": _SHEET,
        "xl/styles.xml": _STYLES,
        "xl/sharedStrings.xml": _SST,
        "xl/calcChain.xml": _CALC,
    }


def handmade(path: Path) -> Path:
    return write_package(path, handmade_parts())


# ------------------------------------------------------------------ hostile / damaged inputs
def zip_bomb(path: Path) -> Path:
    parts = handmade_parts()
    parts["xl/media/bomb.bin"] = b"\x00" * (8 * 1024 * 1024)  # ~8000:1 once deflated
    return write_package(path, parts)


def traversal(path: Path) -> Path:
    parts = handmade_parts()
    parts["../evil.txt"] = "x"
    return write_package(path, parts)


def xxe(path: Path) -> Path:
    parts = handmade_parts()
    parts["xl/sharedStrings.xml"] = _SST.replace(
        "<sst ", '<!DOCTYPE sst [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>\n<sst ', 1
    ).replace("<t>Name</t>", "<t>&xxe;</t>")
    return write_package(path, parts)


def strict(path: Path) -> Path:
    parts = handmade_parts()
    parts["xl/workbook.xml"] = _WORKBOOK.replace(
        "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "http://purl.oclc.org/ooxml/spreadsheetml/main",
    )
    return write_package(path, parts)


def xlsb_like(path: Path) -> Path:
    parts = handmade_parts()
    parts["[Content_Types].xml"] = _CT.replace(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
        "application/vnd.ms-excel.sheet.binary.macroEnabled.main",
    )
    return write_package(path, parts)


def ods_like(path: Path) -> Path:
    return write_package(
        path, {"mimetype": "application/vnd.oasis.opendocument.spreadsheet", "content.xml": "<x/>"}
    )


def encrypted(path: Path) -> Path:
    body = (
        bytes.fromhex("D0CF11E0A1B11AE1")
        + b"\x00" * 1000
        + "EncryptedPackage".encode("utf-16-le")
        + b"\x00" * 100
    )
    path.write_bytes(body.ljust(2048, b"\x00"))  # whole 512-byte sectors, like a real CFB
    return path


def truncated(path: Path) -> Path:
    full_path = handmade(path.with_suffix(".full.xlsx"))
    full = full_path.read_bytes()
    full_path.unlink()
    path.write_bytes(full[: len(full) // 2])
    return path


def invalid_xml(path: Path) -> Path:
    parts = handmade_parts()
    parts["xl/worksheets/sheet1.xml"] = _SHEET.replace("</sheetData>", "<row r='9'><c r='A9'></sheetData>")
    return write_package(path, parts)


def fake_extension(path: Path) -> Path:
    path.write_bytes(b"this is plain text pretending to be a workbook\n")
    return path


# ------------------------------------------------------------------ CSV
def csv_file(
    path: Path, encoding: str = "utf-8", bom: bool = False, delimiter: str = ",", newline: str = "\r\n"
) -> Path:
    rows = [
        ["id", "name", "phone", "note"],
        ["00123", "أحمد محمد", "0771234567", 'قال "مرحبا"'],
        ["12345678901234567890", "فاطمة", "", "سطر\nثانٍ"],
        ["3", "علي", "0773", "a" + delimiter + "b"],
    ]
    lines = []
    for row in rows:
        out = []
        for f in row:
            if any(ch in f for ch in (delimiter, '"', "\n", "\r")):
                f = '"' + f.replace('"', '""') + '"'
            out.append(f)
        lines.append(delimiter.join(out))
    text = newline.join(lines) + newline
    data = text.encode(encoding)
    if bom:
        data = {"utf-8": b"\xef\xbb\xbf", "utf-16-le": b"\xff\xfe"}[encoding] + data
    path.write_bytes(data)
    return path


BUILDERS: dict[str, Callable[[Path], Path]] = {
    "normal_students.xlsx": normal_students,
    "dirty_quality.xlsx": dirty_quality,
    "formulas.xlsx": formulas,
    "merged_hidden.xlsx": merged_hidden,
    "tables_filters.xlsx": tables_filters,
    "unsupported_features.xlsx": unsupported_features,
    "long_numbers.xlsx": long_numbers,
    "dates_mixed.xlsx": dates_1904,
    "excel_like.xlsx": handmade,
    "malicious_zip_bomb.xlsx": zip_bomb,
    "malicious_traversal.xlsx": traversal,
    "malicious_xxe.xlsx": xxe,
    "malicious_encrypted.xlsx": encrypted,
    "malicious_fake_extension.xlsx": fake_extension,
    "unsupported_strict.xlsx": strict,
    "unsupported_xlsb.xlsx": xlsb_like,
    "unsupported_ods.xlsx": ods_like,
    "corrupt_truncated.xlsx": truncated,
    "corrupt_invalid_xml.xlsx": invalid_xml,
    "csv_utf8.csv": csv_file,
    "csv_utf8_bom.csv": lambda p: csv_file(p, bom=True),
    "csv_utf16le.csv": lambda p: csv_file(p, encoding="utf-16-le", bom=True),
    "csv_cp1256.csv": lambda p: csv_file(p, encoding="cp1256"),
    "csv_semicolon_lf.csv": lambda p: csv_file(p, delimiter=";", newline="\n"),
    "legacy_students.xls": legacy_students,
}


# ------------------------------------------------------------------ matching (Phase 6)
MATCH_LEFT_HEADERS = ["الرقم الوطني", "الاسم", "تاريخ الميلاد", "الهاتف"]
MATCH_RIGHT_HEADERS = ["الاسم الكامل", "رقم الهوية", "الجوال", "تاريخ الميلاد", "ملاحظات"]
# (id, name, birth, phone) — left sheet rows 2..
MATCH_LEFT = [
    ("1001", "أحمد محمد علي حسن", "2001-01-15", "0771234567"),  # 2: exact
    ("1002", "فاطمة عبد الله صالح", "2002-02-01", "0772345678"),  # 3: spelling variant
    ("1003", "إبراهيم خالد أحمد", "2000-03-10", "0773456789"),  # 4: hamza/alef only
    ("1004", "آمنة سعيد ناصر", "1999-04-05", "0774567890"),  # 5: word order
    ("1005", "عبد الرحمن يحيى", "2003-05-20", "0775678901"),  # 6: same name, other ID -> conflict
    ("1006", "مريم علي قاسم", "2001-06-30", ""),  # 7: phone missing on both sides
    ("1007", "خالد عمر سالم", "1998-07-07", "0777777777"),  # 8: registered twice -> one to many
    ("1008", "سارة حسن", "2004-08-08", "0778888888"),  # 9: similar to another person
    ("1009", "يوسف أحمد", "2005-09-09", "0779999999"),  # 10: no counterpart
]
# (name, id, phone, birth, note) — right sheet rows 2..
MATCH_RIGHT = [
    ("أحمد محمد علي حسن", "1001", "0771234567", "2001-01-15", ""),  # 2 <- L2
    ("فاطمه عبدالله صالح", "1002", "0772345678", "2002-02-01", ""),  # 3 <- L3
    ("ابراهيم خالد احمد", "1003", "0773456789", "2000-03-10", ""),  # 4 <- L4
    ("سعيد ناصر آمنة", "1004", "0774567890", "1999-04-05", ""),  # 5 <- L5
    ("عبد الرحمن يحيى", "2005", "0775678901", "2003-05-20", ""),  # 6: all alike but the ID
    ("مريم علي قاسم", "1006", "", "2001-06-30", ""),  # 7 <- L7
    ("خالد عمر سالم", "1007", "0777777777", "1998-07-07", "تسجيل أول"),  # 8 <- L8
    ("خالد عمر سالم", "1007", "0777777777", "1998-07-07", "تسجيل مكرر"),  # 9 <- L8
    ("سارة حسين", "3008", "0700000000", "1980-12-12", ""),  # 10: other person
    ("نور الهدى محمد", "4001", "0712345678", "2006-10-10", ""),  # 11: no counterpart
]
# Ground truth: (left row, right row) pairs that really are the same person.
MATCH_TRUTH = {(2, 2), (3, 3), (4, 4), (5, 5), (7, 7), (8, 8), (8, 9)}


def matching_pair(path: Path) -> Path:
    """Two worksheets with a known answer key (MATCH_TRUTH) and different column order."""
    wb = _wb(path)
    text = wb.add_format({"num_format": "@"})
    left = wb.add_worksheet("الطلاب")
    left.right_to_left()
    left.write_row(0, 0, MATCH_LEFT_HEADERS)
    for r, row in enumerate(MATCH_LEFT, start=1):
        for c, value in enumerate(row):
            if value:
                left.write_string(r, c, value, text)
    right = wb.add_worksheet("السجل")
    right.right_to_left()
    right.write_row(0, 0, MATCH_RIGHT_HEADERS)
    for r, row in enumerate(MATCH_RIGHT, start=1):
        for c, value in enumerate(row):
            if value:
                right.write_string(r, c, value, text)
    wb.close()
    return path


BUILDERS["matching_pair.xlsx"] = matching_pair


def matching_files(left_path: Path, right_path: Path) -> tuple[Path, Path]:
    """The matching pair as two separate workbooks (cross-file merge / reconciliation)."""
    for path, name, headers, data in (
        (left_path, "الطلاب", MATCH_LEFT_HEADERS, MATCH_LEFT),
        (right_path, "السجل", MATCH_RIGHT_HEADERS, MATCH_RIGHT),
    ):
        wb = _wb(path)
        text = wb.add_format({"num_format": "@"})
        sheet = wb.add_worksheet(name)
        sheet.right_to_left()
        sheet.write_row(0, 0, headers)
        for r, row in enumerate(data, start=1):
            for c, value in enumerate(row):
                if value:
                    sheet.write_string(r, c, value, text)
        wb.close()
    return left_path, right_path


DUP_HEADERS = ["الرقم الوطني", "الاسم", "الهاتف", "المدينة", "ملاحظات"]
# (id, name, phone, city, note) — rows 2..
DUP_ROWS = [
    ("1001", "أحمد محمد علي", "0771234567", "عدن", ""),  # 2
    ("1001", "أحمد محمد علي", "0771234567", "عدن", ""),  # 3: exact copy of 2
    ("1002", "فاطمة عبد الله صالح", "0772345678", "صنعاء", "قديم"),  # 4
    ("1002", "فاطمه عبدالله صالح", "", "صنعاء", "جديد"),  # 5: same ID, phone missing, note differs
    ("2001", "خالد عمر سالم", "0773333333", "تعز", ""),  # 6
    ("2002", "سالم يحيى ناصر", "0774444444", "إب", ""),  # 7: unique
]


def duplicates(path: Path) -> Path:
    """One sheet with duplicate records: an exact copy and a by-ID duplicate with differences."""
    wb = _wb(path)
    text = wb.add_format({"num_format": "@"})
    sheet = wb.add_worksheet("المسجلون")
    sheet.right_to_left()
    sheet.write_row(0, 0, DUP_HEADERS)
    for r, row in enumerate(DUP_ROWS, start=1):
        for c, value in enumerate(row):
            if value:
                sheet.write_string(r, c, value, text)
    wb.close()
    return path


BUILDERS["duplicates.xlsx"] = duplicates


# Phase 8.1: a registration / census form like the owner's «نموذج تسجيل وحصر البيانات» (merged title,
# header on row 2, validation list, conditional formatting, autofilter, widths, frozen panes).
FORM_HEADERS = ["م", "الاسم الرباعي", "رقم الهوية", "رقم الجوال", "المديرية", "الحالة", "ملاحظات"]
FORM_ROWS: list[tuple[str, str, str, str, str, str, str]] = [
    ("1", "أحمد محمد علي حسن", "01010101", "771234567", "المنصورة", "نازح", ""),
    ("2", "فاطمة عبدالله صالح ناصر", "01010102", "772345678", "الشيخ عثمان", "مقيم", "أرملة"),
    ("3", "خالد سعيد أحمد يحيى", "01010103", "773456789", "كريتر", "نازح", ""),
    ("4", "مريم علي حسن عبده", "01010104", "774567890", "المعلا", "عائد", "ثلاثة أطفال"),
    ("5", "عبدالرحمن يحيى ناصر صالح", "01010105", "775678901", "التواهي", "مقيم", ""),
]


def registration_form(path: Path) -> Path:
    wb = _wb(path)
    ws = wb.add_worksheet("الاستمارة")
    ws.right_to_left()
    title = wb.add_format({"bold": True, "align": "center", "font_size": 14})
    head = wb.add_format({"bold": True, "bg_color": "#DDEBF7", "border": 1})
    text = wb.add_format({"num_format": "@"})
    ws.merge_range(0, 0, 0, len(FORM_HEADERS) - 1, "نموذج تسجيل وحصر البيانات", title)
    ws.write_row(1, 0, FORM_HEADERS, head)
    for r, row in enumerate(FORM_ROWS, start=2):
        for c, value in enumerate(row):
            if value:
                ws.write_string(r, c, value, text if c in (2, 3) else None)
    last = len(FORM_ROWS) + 2
    ws.set_column(1, 1, 28)
    ws.set_column(4, 4, 16)
    ws.freeze_panes(2, 0)
    ws.autofilter(1, 0, last - 1, len(FORM_HEADERS) - 1)
    ws.data_validation(2, 5, 200, 5, {"validate": "list", "source": ["نازح", "مقيم", "عائد"]})
    ws.conditional_format(
        2, 6, 200, 6, {"type": "no_blanks", "format": wb.add_format({"bg_color": "#FFF2CC"})}
    )
    wb.close()
    return path


BUILDERS["registration_form.xlsx"] = registration_form

# The same people collected again in the field: other header words (synonyms), other column order,
# one new person and one typo, as a second census file usually is.
SURVEY_HEADERS = ["الرقم الوطني", "الإسم الرباعي", "الهاتف", "المنطقة", "تاريخ الحصر"]
SURVEY_ROWS = [
    ("01010101", "احمد محمد علي حسن", "771234567", "المنصورة", "2026-11-02"),
    ("01010102", "فاطمه عبدالله صالح ناصر", "772345678", "الشيخ عثمان", "2026-11-02"),
    ("01010104", "مريم علي حسن عبده", "774567890", "المعلا", "2026-11-03"),
    ("01010199", "سالم ناصر عوض", "776000111", "خور مكسر", "2026-11-03"),
]


def field_survey(path: Path) -> Path:
    wb = _wb(path)
    ws = wb.add_worksheet("الحصر الميداني")
    ws.right_to_left()
    text = wb.add_format({"num_format": "@"})
    ws.write_row(0, 0, SURVEY_HEADERS)
    for r, row in enumerate(SURVEY_ROWS, start=1):
        for c, value in enumerate(row):
            ws.write_string(r, c, value, text)
    wb.close()
    return path


BUILDERS["field_survey.xlsx"] = field_survey
