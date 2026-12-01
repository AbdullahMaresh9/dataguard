"""Phase 0 spike: build a feature-rich XLSX fixture with XlsxWriter.

This is NOT production code. It exists only to gather evidence for the
Excel Preservation strategy (docs/EXCEL_PRESERVATION.md).
"""
import base64
import io
import sys

import xlsxwriter

OUT = sys.argv[1] if len(sys.argv) > 1 else "fixture_features.xlsx"

# 1x1 PNG (red pixel)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
)

wb = xlsxwriter.Workbook(OUT)
wb.set_properties({"title": "DataGuard Fixture", "author": "Phase0 Spike", "company": "DG"})
wb.set_custom_property("Department", "QA")

ws = wb.add_worksheet("الطلاب")
ws.right_to_left()

hdr = wb.add_format({"bold": True, "bg_color": "#DDEBF7", "border": 1, "align": "center"})
money = wb.add_format({"num_format": "#,##0.00", "font_color": "#9C0006"})
datef = wb.add_format({"num_format": "yyyy-mm-dd"})
idf = wb.add_format({"num_format": "@"})

headers = ["الرقم الجامعي", "الاسم", "الهاتف", "المبلغ", "التاريخ", "الإجمالي"]
ws.write_row(0, 0, headers, hdr)
rows = [
    ["0012345", "محمد أحمد علي صالح", "0771234567", 100.5, 45000],
    ["0012346", "أحمد  محمد", "0777654321", 250.0, 45001],
    ["0012347", "إبراهيم عبد الله", "0712345678", 75.25, 45002],
]
for i, r in enumerate(rows, start=1):
    ws.write_string(i, 0, r[0], idf)
    ws.write_string(i, 1, r[1])
    ws.write_string(i, 2, r[2], idf)
    ws.write_number(i, 3, r[3], money)
    ws.write_number(i, 4, r[4], datef)
    ws.write_formula(i, 5, f"=D{i+1}*2", money, r[3] * 2)

ws.merge_range("A6:C6", "خلايا مدمجة", hdr)
ws.write_formula("D7", "=SUM(D2:D4)", money, 425.75)
ws.set_column("B:B", 30)
ws.set_column("G:G", 10, None, {"hidden": True})
ws.set_row(4, 30)
ws.set_row(7, None, None, {"hidden": True})
ws.freeze_panes(1, 0)
ws.data_validation("C2:C100", {"validate": "length", "criteria": "==", "value": 10})
ws.conditional_format("D2:D4", {"type": "cell", "criteria": ">", "value": 200, "format": money})
ws.conditional_format("D2:D4", {"type": "data_bar", "data_bar_2010": True})  # x14 extension
ws.write_comment("B2", "تعليق اختبار")
ws.write_url("A10", "https://example.com", string="رابط")
ws.insert_image("H2", "pixel.png", {"image_data": io.BytesIO(PNG)})
ws.add_sparkline("G2", {"range": "الطلاب!D2:D4"})

ws2 = wb.add_worksheet("Table")
ws2.add_table("A1:C4", {"name": "StudentsTbl", "columns": [{"header": "ID"}, {"header": "Name"}, {"header": "Score"}],
                        "data": [["1", "a", 10], ["2", "b", 20], ["3", "c", 30]]})
ws2.data_validation("D2:D10", {"validate": "list", "source": ["نعم", "لا"]})
ws2.autofilter("F1:G5")
ws2.write_row("F1", ["k", "v"])

chart = wb.add_chart({"type": "column"})
chart.add_series({"values": "='Table'!$C$2:$C$4"})
ws2.insert_chart("I2", chart)

wb.define_name("Amounts", "='الطلاب'!$D$2:$D$4")
wb.close()
print("written", OUT)
