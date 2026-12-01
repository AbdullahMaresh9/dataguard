"""Mandatory integrity tests for cell edits + save (TESTING_STRATEGY.md §5: A, B, C, H, I, R)."""

from __future__ import annotations

import base64
import builtins
import io
import os
import re
import stat
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.infrastructure.excel.engine import ExcelEngine, NullSink
from tests.fixtures import factory
from tests.support import (
    API,
    create_ws,
    current_version_file,
    edit,
    import_file,
    rows,
    save,
    sha256,
    worksheets,
    ws_root,
)

pytestmark = pytest.mark.integrity

ROW_RE = re.compile(rb"<(?:\w+:)?row\b[^>]*?\br=\"(\d+)\"[^>]*?(?:/>|>.*?</(?:\w+:)?row>)", re.S)
CELL_RE = re.compile(rb"<(?:\w+:)?c\b[^>]*?\br=\"([A-Z]+\d+)\"[^>]*?(?:/>|>.*?</(?:\w+:)?c>)", re.S)


def parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def sheet_rows(xml: bytes) -> dict[int, bytes]:
    return {int(m.group(1)): m.group(0) for m in ROW_RE.finditer(xml)}


def row_cells(row_xml: bytes) -> dict[str, bytes]:
    return {m.group(1).decode(): m.group(0) for m in CELL_RE.finditer(row_xml)}


def attr(cell_xml: bytes, name: str) -> str | None:
    m = re.search(rb"\s" + name.encode() + rb'="([^"]*)"', cell_xml.split(b">", 1)[0])
    return m.group(1).decode() if m else None


def manifest(path: Path, fmt: str = "xlsx") -> dict[str, Any]:
    engine = ExcelEngine()
    result = engine.inspect(path, engine.probe(path, fmt), NullSink(), sheet_name="x")
    return result.manifest


def fingerprints(sheet: dict[str, Any]) -> dict[int, bytes]:
    raw = base64.b64decode(sheet["cells"]["rowFingerprints"])
    return {int.from_bytes(raw[i : i + 4], "big"): raw[i + 4 : i + 20] for i in range(0, len(raw), 20)}


def imported(client: TestClient, tmp_path: Path, builder: Any, name: str) -> tuple[str, dict[str, Any], Path]:
    src = builder(tmp_path / name)
    ws = create_ws(client)
    return ws, import_file(client, ws, src), src


# ------------------------------------------------------------------ A
def test_a_original_never_changes(
    client: TestClient, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = factory.normal_students(tmp_path / "students.xlsx")
    before = sha256(src)
    writes: list[str] = []
    real_open = builtins.open

    def guarded_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if isinstance(file, (str, os.PathLike)) and "vault" in str(file) and any(c in mode for c in "wax+"):
            writes.append(str(file))
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(io, "open", guarded_open)
    ws = create_ws(client)
    f = import_file(client, ws, src)
    vault = ws_root(settings.data_dir, ws) / "vault" / "originals" / f"{before}.xlsx"
    assert sha256(vault) == before
    assert not vault.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)  # read-only
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "تعديل"})
    assert save(client, f["id"])["status"] == "succeeded"
    edit(client, ws, sheet["id"], 3, 2, {"t": "s", "raw": "تعديل ثان"})
    assert save(client, f["id"])["status"] == "succeeded"
    assert sha256(src) == before and sha256(vault) == before
    assert writes == []  # no vault file was ever opened for writing
    versions = sorted((ws_root(settings.data_dir, ws) / "versions" / f["id"]).iterdir())
    assert [p.name for p in versions] == ["v0003.xlsx"]  # ADR-037: only the current version is kept


# ------------------------------------------------------------------ B
def test_b_cell_edit_touches_nothing_else(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    ws, f, src = imported(client, tmp_path, lambda p: factory.normal_students(p, rows=300), "big.xlsx")
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 120, 2, {"t": "s", "raw": "اسم مصحح"})
    assert save(client, f["id"])["status"] == "succeeded"
    out = current_version_file(settings.data_dir, ws, client.get(f"{API}/files/{f['id']}").json())
    a, b = parts(src), parts(out)
    assert list(a) == list(b)  # same parts, same order
    changed = [n for n in a if a[n] != b[n]]
    assert changed == ["xl/worksheets/sheet1.xml"]  # no formulas → calcPr untouched too
    rows_a, rows_b = sheet_rows(a["xl/worksheets/sheet1.xml"]), sheet_rows(b["xl/worksheets/sheet1.xml"])
    assert rows_a.keys() == rows_b.keys()
    assert [r for r in rows_a if rows_a[r] != rows_b[r]] == [120]
    cells_a, cells_b = row_cells(rows_a[120]), row_cells(rows_b[120])
    assert [c for c in cells_a if cells_a[c] != cells_b[c]] == ["B120"]
    head = a["xl/worksheets/sheet1.xml"].split(b"<sheetData", 1)[0]
    assert b["xl/worksheets/sheet1.xml"].startswith(head)  # dimension, views, cols untouched
    tail = a["xl/worksheets/sheet1.xml"].split(b"</sheetData>", 1)[1]
    assert b["xl/worksheets/sheet1.xml"].endswith(tail)
    assert openpyxl.load_workbook(out)["الطلاب"]["B120"].value == "اسم مصحح"


# ------------------------------------------------------------------ C
def test_c_edited_cells_keep_their_style(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    ws, f, src = imported(client, tmp_path, factory.normal_students, "s.xlsx")
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 5, {"t": "n", "raw": "2500.75"})  # money, bordered
    edit(client, ws, sheet["id"], 3, 6, {"t": "d", "raw": "2025-06-30"})  # date style
    edit(client, ws, sheet["id"], 1, 1, {"t": "s", "raw": "رقم الطالب"})  # header: bold + fill + border
    edit(client, ws, sheet["id"], 4, 1, {"t": "s", "raw": "000777"})  # "@" text format
    assert save(client, f["id"])["status"] == "succeeded"
    out = current_version_file(settings.data_dir, ws, client.get(f"{API}/files/{f['id']}").json())
    a, b = parts(src), parts(out)
    assert a["xl/styles.xml"] == b["xl/styles.xml"]
    ra, rb = sheet_rows(a["xl/worksheets/sheet1.xml"]), sheet_rows(b["xl/worksheets/sheet1.xml"])
    for ref, row in (("E2", 2), ("F3", 3), ("A1", 1), ("A4", 4)):
        assert attr(row_cells(ra[row])[ref], "s") == attr(row_cells(rb[row])[ref], "s"), ref
    wa, wb = openpyxl.load_workbook(src)["الطلاب"], openpyxl.load_workbook(out)["الطلاب"]
    for ref in ("E2", "F3", "A1", "A4"):
        assert wa[ref].number_format == wb[ref].number_format
        assert wa[ref].font.b == wb[ref].font.b and wa[ref].fill.fgColor.rgb == wb[ref].fill.fgColor.rgb
    assert wb["E2"].value == 2500.75
    assert wb["F3"].value.date().isoformat() == "2025-06-30"
    assert wb["A4"].value == "000777" and wb["A1"].value == "رقم الطالب"


# ------------------------------------------------------------------ H (cell edits)
def test_h_structure_identical_after_edits(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    ws, f, src = imported(client, tmp_path, factory.tables_filters, "t.xlsx")
    sheet = worksheets(client, f["id"])[0]
    edit(
        client, ws, sheet["id"], 3, 2, {"t": "s", "raw": "Changed"}
    )  # body cell of a table, inside DV columns
    edit(client, ws, sheet["id"], 4, 3, {"t": "n", "raw": "77"})
    assert save(client, f["id"])["status"] == "succeeded"
    out = current_version_file(settings.data_dir, ws, client.get(f"{API}/files/{f['id']}").json())
    m1, m2 = manifest(src), manifest(out)
    assert m1["workbook"] == m2["workbook"]  # sheets, order, names, defined names, protection
    assert m1["features"] == m2["features"]
    for s1, s2 in zip(m1["sheets"], m2["sheets"], strict=True):
        assert {k: v for k, v in s1.items() if k != "cells"} == {k: v for k, v in s2.items() if k != "cells"}
        assert "nonDataElementsSha256" in s1 and "tableParts" in s1
    fp1, fp2 = fingerprints(m1["sheets"][0]), fingerprints(m2["sheets"][0])
    assert fp1.keys() == fp2.keys()
    assert sorted(r for r in fp1 if fp1[r] != fp2[r]) == [3, 4]  # only the edited rows
    assert fingerprints(m1["sheets"][1]) == fingerprints(m2["sheets"][1])
    p1 = {p["name"]: p["sha256"] for p in m1["package"]["parts"]}
    p2 = {p["name"]: p["sha256"] for p in m2["package"]["parts"]}
    assert p1.keys() == p2.keys()
    assert {n for n in p1 if p1[n] != p2[n]} == {"xl/worksheets/sheet1.xml"}


# ------------------------------------------------------------------ I
def test_i_formulas_survive_and_are_marked_stale(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    ws, f, src = imported(client, tmp_path, factory.formulas, "f.xlsx")
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "n", "raw": "9"})  # B2 feeds D2 and D6 (and the array)
    edit(client, ws, sheet["id"], 5, 3, {"t": "n", "raw": "11"})  # C5 next to D5's formula
    assert save(client, f["id"])["status"] == "succeeded"
    out = current_version_file(settings.data_dir, ws, client.get(f"{API}/files/{f['id']}").json())
    a, b = parts(src), parts(out)
    f_re = re.compile(rb"<(?:\w+:)?f\b[^>]*?(?:/>|>.*?</(?:\w+:)?f>)", re.S)
    for name in a:
        if name.startswith("xl/worksheets/"):
            assert f_re.findall(a[name]) == f_re.findall(b[name]), name  # every <f> identical, none lost
    assert b'fullCalcOnLoad="1"' in b["xl/workbook.xml"]
    assert "xl/calcChain.xml" not in b or a.get("xl/calcChain.xml") == b.get("xl/calcChain.xml")
    wb = openpyxl.load_workbook(out)
    assert wb["Data"]["D2"].value == "=B2*C2" and wb["Data"]["B2"].value == 9
    data = rows(client, sheet["id"], 2, 2)[0]
    assert data["cells"][3]["t"] == "f" and data["cells"][3]["stale"] is True
    cell = client.get(f"{API}/worksheets/{sheet['id']}/cells/D2").json()
    assert cell["current"]["stale"] is True and cell["current"]["formula"] == "B2*C2"


@pytest.mark.filterwarnings("ignore:Workbook contains no default style")
def test_i_overwriting_a_formula_removes_calc_chain_entry(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    ws, f, src = imported(client, tmp_path, factory.handmade, "h.xlsx")
    assert "xl/calcChain.xml" in parts(src)
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 3, 4, {"t": "n", "raw": "1"})  # D3: shared-formula child → value
    assert save(client, f["id"])["status"] == "succeeded"
    out = current_version_file(settings.data_dir, ws, client.get(f"{API}/files/{f['id']}").json())
    b = parts(out)
    assert "xl/calcChain.xml" not in b and b"calcChain" not in b["[Content_Types].xml"]
    assert b'fullCalcOnLoad="1"' in b["xl/workbook.xml"]
    assert openpyxl.load_workbook(out)["Excel"]["D4"].value.startswith("=")


# ------------------------------------------------------------------ R
@pytest.mark.parametrize(
    "name", ["csv_utf8.csv", "csv_utf8_bom.csv", "csv_utf16le.csv", "csv_cp1256.csv", "csv_semicolon_lf.csv"]
)
def test_r_csv_edit_keeps_every_other_line(
    client: TestClient, settings: Settings, tmp_path: Path, name: str
) -> None:
    ws, f, src = imported(client, tmp_path, factory.BUILDERS[name], name)
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "محمود علي"})
    assert save(client, f["id"])["status"] == "succeeded"
    out = current_version_file(settings.data_dir, ws, client.get(f"{API}/files/{f['id']}").json())
    raw_a, raw_b = src.read_bytes(), out.read_bytes()
    bom = (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")
    assert any(raw_a.startswith(x) for x in bom) == any(raw_b.startswith(x) for x in bom)
    assert raw_a[:3] == raw_b[:3] or not any(raw_a.startswith(x) for x in bom)
    enc = {"csv_utf16le.csv": "utf-16", "csv_cp1256.csv": "cp1256"}.get(name, "utf-8-sig")
    text_a, text_b = raw_a.decode(enc), raw_b.decode(enc)
    eol = "\r\n" if "\r\n" in text_a else "\n"
    assert text_b.count(eol) == text_a.count(eol) and ("\r\n" in text_b) == ("\r\n" in text_a)
    la, lb = text_a.split(eol), text_b.split(eol)
    changed = [i for i, (x, y) in enumerate(zip(la, lb, strict=True)) if x != y]
    assert changed == [1] and "محمود علي" in lb[1]
    # bytes before and after the edited record are identical
    first_eol = raw_a.index(
        eol.encode(enc.replace("-sig", "")) if enc != "utf-16" else eol.encode("utf-16-le")
    )
    assert raw_b[: first_eol + 1] == raw_a[: first_eol + 1]
