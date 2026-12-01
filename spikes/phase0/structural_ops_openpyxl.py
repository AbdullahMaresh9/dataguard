"""Phase 0 spike: does openpyxl delete_rows() keep dependent structures consistent?

Builds a tiny workbook, deletes row 2, and reports what happened to:
formulas referencing later rows, merged ranges, data validation,
conditional formatting and defined names.
"""
import openpyxl
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import PatternFill
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

wb = openpyxl.Workbook()
ws = wb.active
for r in range(1, 8):
    ws.cell(r, 1, r * 10)
ws["B7"] = "=SUM(A1:A6)"
ws["C5"] = "=A5*2"
ws.merge_cells("D5:E5")
dv = DataValidation(type="whole", operator="between", formula1="0", formula2="100")
dv.add("F5:F6"); ws.add_data_validation(dv)
ws.conditional_formatting.add("G5:G6", CellIsRule(operator="greaterThan", formula=["1"],
                                                    fill=PatternFill("solid", start_color="FFFF00")))
wb.defined_names["Row5"] = DefinedName("Row5", attr_text="Sheet!$A$5")

ws.delete_rows(2, 1)

print("After delete_rows(2):")
print("  A6 (was A7) value:", ws["A6"].value)
print("  B6 (was B7 '=SUM(A1:A6)') :", ws["B6"].value, "  <- expected =SUM(A1:A5)")
print("  C4 (was C5 '=A5*2')       :", ws["C4"].value, "  <- expected =A4*2")
print("  merged ranges            :", [str(m) for m in ws.merged_cells.ranges], " <- expected D4:E4")
print("  data validation sqref    :", [str(d.sqref) for d in ws.data_validations.dataValidation], " <- expected F4:F5")
print("  conditional formatting   :", [str(r.sqref) for r in ws.conditional_formatting], " <- expected G4:G5")
print("  defined name Row5        :", wb.defined_names["Row5"].attr_text, " <- expected Sheet!$A$4")
