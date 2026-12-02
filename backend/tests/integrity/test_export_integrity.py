"""Mandatory integrity tests for exports (TESTING_STRATEGY.md §5: H, I, P; EXCEL_PRESERVATION.md §9).

H — the exported workbook has the structure of the source: same manifest as the saved version, and
    versus the original only the expected differences (edited rows of the edited sheet part).
I — every formula survives export byte-identically; ``fullCalcOnLoad=1``; cached values stale.
P — a failed export (disk full, invalid folder, verification failure, power cut) leaves no partial
    file in the target folder and no staged file in the workspace.
"""

from __future__ import annotations

import base64
import errno
import io
import json
import re
import sqlite3
import zipfile
from pathlib import Path
from typing import Any, BinaryIO

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.infrastructure.excel import export_writer
from app.infrastructure.excel.engine import ExcelEngine, NullSink
from app.infrastructure.filesystem.export_files import LocalExportFiles
from tests.fixtures import factory
from tests.integrity.test_save_faults import _fresh_client, _login, _run_child
from tests.support import (
    API,
    cell_set,
    create_ws,
    current_version_file,
    edit,
    import_file,
    rows,
    save,
    sha256,
    wait_job,
    worksheets,
    ws_root,
)

pytestmark = pytest.mark.integrity

F_RE = re.compile(rb"<(?:\w+:)?f\b[^>]*?(?:/>|>.*?</(?:\w+:)?f>)", re.S)


def manifest(path: Path, fmt: str = "xlsx") -> dict[str, Any]:
    engine = ExcelEngine()
    return engine.inspect(path, engine.probe(path, fmt), NullSink(), sheet_name="x").manifest


def fingerprints(sheet: dict[str, Any]) -> dict[int, bytes]:
    raw = base64.b64decode(sheet["cells"]["rowFingerprints"])
    return {int.from_bytes(raw[i : i + 4], "big"): raw[i + 4 : i + 20] for i in range(0, len(raw), 20)}


def parts(data: bytes | Path) -> dict[str, bytes]:
    src = io.BytesIO(data) if isinstance(data, bytes) else data
    with zipfile.ZipFile(src) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def export(
    client: TestClient, file_id: str, fmt: str = "xlsx", mode: str = "download", **extra: Any
) -> dict[str, Any]:
    r = client.post(
        f"{API}/exports", json={"fileId": file_id, "format": fmt, "target": {"mode": mode}, **extra}
    )
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["jobId"])
    out = dict(client.get(f"{API}/exports/{r.json()['exportId']}").json())
    out["job"] = job
    return out


def download(client: TestClient, exp: dict[str, Any]) -> bytes:
    r = client.get(f"{API}/exports/{exp['id']}/download")
    assert r.status_code == 200, r.text
    return r.content


def files_in(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


# ------------------------------------------------------------------ H
@pytest.mark.parametrize(
    ("builder", "edits"),
    [
        (factory.tables_filters, [(3, 2, {"t": "s", "raw": "Changed"}), (4, 3, {"t": "n", "raw": "77"})]),
        (factory.merged_hidden, [(3, 1, {"t": "s", "raw": "x"})]),
        (factory.unsupported_features, [(2, 1, {"t": "s", "raw": "edited"})]),
        (factory.dates_1904, [(2, 2, {"t": "n", "raw": "5"})]),
        (factory.long_numbers, [(2, 3, {"t": "s", "raw": "edited"})]),
    ],
    ids=["tables_filters", "merged_hidden", "unsupported_features", "dates_1904", "long_numbers"],
)
def test_h_exported_structure_equals_source_plus_expected_diffs(
    client: TestClient, settings: Settings, tmp_path: Path, builder: Any, edits: list[Any]
) -> None:
    ws = create_ws(client)
    src = builder(tmp_path / "src.xlsx")
    f = import_file(client, ws, src)
    sheet = worksheets(client, f["id"])[0]
    for row, col, value in edits:
        edit(client, ws, sheet["id"], row, col, value)
    assert save(client, f["id"])["status"] == "succeeded"
    f = client.get(f"{API}/files/{f['id']}").json()
    exp = export(client, f["id"])
    assert exp["status"] == "completed", exp
    out = tmp_path / "exported.xlsx"
    out.write_bytes(download(client, exp))
    version = current_version_file(settings.data_dir, ws, f)
    assert out.read_bytes() == version.read_bytes()
    m0, m1 = manifest(src), manifest(out)
    assert m0["workbook"]["sheets"] == m1["workbook"]["sheets"]  # names, order, state
    assert m0["workbook"]["definedNames"] == m1["workbook"]["definedNames"]
    assert {k: v for k, v in m0["workbook"].items() if k != "calcPr"} == {
        k: v for k, v in m1["workbook"].items() if k != "calcPr"
    }
    assert m0["features"] == m1["features"] and m0["styles"] == m1["styles"]
    for s0, s1 in zip(m0["sheets"], m1["sheets"], strict=True):
        # merges, CF, DV, tables, autofilter, hyperlinks, drawings, cols/rows, views, protection
        assert {k: v for k, v in s0.items() if k != "cells"} == {k: v for k, v in s1.items() if k != "cells"}
    fp0, fp1 = fingerprints(m0["sheets"][0]), fingerprints(m1["sheets"][0])
    assert fp0.keys() == fp1.keys()
    assert sorted(r for r in fp0 if fp0[r] != fp1[r]) == sorted({r for r, _c, _v in edits})
    for s0, s1 in zip(m0["sheets"][1:], m1["sheets"][1:], strict=True):
        assert fingerprints(s0) == fingerprints(s1)
    p0 = {p["name"]: p["sha256"] for p in m0["package"]["parts"]}
    p1 = {p["name"]: p["sha256"] for p in m1["package"]["parts"]}
    assert list(p0) == list(p1)  # same parts in the same order
    changed = {n for n in p0 if p0[n] != p1[n]}
    assert (
        changed <= {sheet_part(m0, 0), "xl/workbook.xml", "xl/sharedStrings.xml"}
        and sheet_part(m0, 0) in changed
    )
    assert m0["package"]["relationships"] == m1["package"]["relationships"]


def sheet_part(m: dict[str, Any], index: int) -> str:
    return str(m["sheets"][index]["part"])


def test_h_unedited_file_exports_byte_identical_to_the_original(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    for builder, name in ((factory.unsupported_features, "u.xlsx"), (factory.handmade, "h.xlsx")):
        src = builder(tmp_path / name)
        f = import_file(client, ws, src)
        exp = export(client, f["id"])
        assert download(client, exp) == src.read_bytes()
        assert exp["sha256"] == sha256(src)


# ------------------------------------------------------------------ I
def test_i_formulas_survive_export(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    ws = create_ws(client)
    src = factory.formulas(tmp_path / "f.xlsx")
    f = import_file(client, ws, src)
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "n", "raw": "9"})
    assert save(client, f["id"])["status"] == "succeeded"
    exp = export(client, f["id"])
    data = download(client, exp)
    a, b = parts(src), parts(data)
    for name in a:
        if name.startswith("xl/worksheets/"):
            assert F_RE.findall(a[name]) == F_RE.findall(b[name]), name  # every <f> identical, none lost
    assert b'fullCalcOnLoad="1"' in b["xl/workbook.xml"]
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb["Data"]["D2"].value == "=B2*C2" and wb["Summary"]["B2"].value == "=SUM(Totals)"
    assert exp["verification"]["formulaCount"] == 8
    data_row = rows(client, sheet["id"], 2, 2)[0]
    assert data_row["cells"][3]["stale"] is True  # old cached value flagged, not recomputed


def test_i_calc_chain_kept_when_no_formula_cell_changes(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    src = factory.handmade(tmp_path / "h.xlsx")
    f = import_file(client, ws, src)
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "n", "raw": "11"})  # B2: an input of D2, not a formula cell
    assert save(client, f["id"])["status"] == "succeeded"
    exp = export(client, f["id"])
    a, b = parts(src), parts(download(client, exp))
    assert b["xl/calcChain.xml"] == a["xl/calcChain.xml"]
    assert b"calcChain" in b["[Content_Types].xml"] and b"calcChain" in b["xl/_rels/workbook.xml.rels"]
    assert exp["verification"]["calcChain"] == "xl/calcChain.xml"


def test_i_calc_chain_removed_with_its_relationship_when_a_formula_becomes_a_value(
    client: TestClient, tmp_path: Path
) -> None:
    ws = create_ws(client)
    src = factory.handmade(tmp_path / "h.xlsx")
    f = import_file(client, ws, src)
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 6, 4, {"t": "n", "raw": "1"})  # D6 =SUM(...) → value
    assert save(client, f["id"])["status"] == "succeeded"
    b = parts(download(client, export(client, f["id"])))
    assert "xl/calcChain.xml" not in b
    assert (
        b"calcChain" not in b["[Content_Types].xml"] and b"calcChain" not in b["xl/_rels/workbook.xml.rels"]
    )
    assert b'fullCalcOnLoad="1"' in b["xl/workbook.xml"]
    wb = openpyxl.load_workbook(io.BytesIO(parts_zip(b)))
    assert wb["Excel"]["D2"].value == "=B2*2" and wb["Excel"]["D6"].value == 1


def parts_zip(p: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in p.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_i_shared_formulas_master_blocked_dependent_unshared(client: TestClient, tmp_path: Path) -> None:
    """D2 is the master of the shared formula D2:D4 (``si=0``); D3 and D4 are dependents."""
    ws = create_ws(client)
    src = factory.handmade(tmp_path / "h.xlsx")
    f = import_file(client, ws, src)
    sheet = worksheets(client, f["id"])[0]
    uid2 = next(r["recordUid"] for r in rows(client, sheet["id"], 2, 2))
    r = client.post(
        f"{API}/operations",
        json={
            "workspaceId": ws,
            "type": "cell_set",
            "items": [{"recordUid": uid2, "col": 4, "newValue": {"t": "n", "raw": "1"}}],
            "acknowledgedRisks": ["FORMULA_OVERWRITTEN"],
        },
        headers={"If-Match": client.get(f"{API}/workspaces/{ws}").headers["etag"]},
    )
    assert r.status_code == 409 and r.json()["code"] == "PRESERVATION_RISK_BLOCKED", r.text
    assert "SHARED_FORMULA_MASTER" in json.dumps(r.json()["params"])
    # a dependent may be edited after a warning: it becomes a standalone formula
    uid3 = next(r["recordUid"] for r in rows(client, sheet["id"], 3, 3))
    warned = cell_set(client, ws, [(uid3, 4, {"t": "f", "raw": "", "formula": "=B3*3"})])
    assert warned.status_code == 409 and warned.json()["code"] == "CONFIRMATION_REQUIRED"
    assert "SHARED_FORMULA_DEPENDENT" in {x["code"] for x in warned.json()["params"]["risks"]}
    edit(client, ws, sheet["id"], 3, 4, {"t": "f", "raw": "", "formula": "=B3*3"})
    assert save(client, f["id"])["status"] == "succeeded"
    b = parts(download(client, export(client, f["id"])))
    sheet_xml = b["xl/worksheets/sheet1.xml"]
    assert b'<c r="D2"><f t="shared" ref="D2:D4" si="0">B2*2</f>' in sheet_xml  # master untouched
    assert b'<c r="D4"><f t="shared" si="0"/>' in sheet_xml  # other dependent untouched
    d3 = re.search(rb'<c r="D3"[^>]*>.*?</c>', sheet_xml, re.S)
    assert d3 is not None and b"<f>B3*3</f>" in d3.group(0) and b"shared" not in d3.group(0)


def test_i_array_formula_range_is_blocked(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.formulas(tmp_path / "f.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    uid = next(r["recordUid"] for r in rows(client, sheet["id"], 7, 7))
    r = client.post(
        f"{API}/operations",
        json={
            "workspaceId": ws,
            "type": "cell_set",
            "items": [{"recordUid": uid, "col": 3, "newValue": {"t": "n", "raw": "1"}}],  # C7 inside B7:C7
            "acknowledgedRisks": [],
        },
        headers={"If-Match": client.get(f"{API}/workspaces/{ws}").headers["etag"]},
    )
    assert r.status_code == 409 and "ARRAY_FORMULA" in json.dumps(r.json()["params"]), r.text


# ------------------------------------------------------------------ XLSM (EV-05 automated side)
def test_xlsm_vba_and_signature_bytes_survive_edit_save_export(client: TestClient, tmp_path: Path) -> None:
    src = factory.macro_xlsm(tmp_path / "m.xlsm", tmp_path)
    signed = factory.with_vba_signature(src, tmp_path / "signed.xlsm")
    ws = create_ws(client)
    f = import_file(client, ws, signed)
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "n", "raw": "99"})
    assert save(client, f["id"])["status"] == "succeeded"
    exp = export(client, f["id"], "xlsm")
    assert exp["status"] == "completed" and exp["fileName"].endswith(".xlsm")
    assert "vba_preserved" in exp["verification"]["checks"]
    a, b = parts(signed), parts(download(client, exp))
    assert b["xl/vbaProject.bin"] == a["xl/vbaProject.bin"]
    assert b["xl/vbaProjectSignature.bin"] == a["xl/vbaProjectSignature.bin"]
    assert b["xl/_rels/vbaProject.bin.rels"] == a["xl/_rels/vbaProject.bin.rels"]
    assert b["[Content_Types].xml"] == a["[Content_Types].xml"]
    assert b"application/vnd.ms-excel.sheet.macroEnabled.main+xml" in b["[Content_Types].xml"]
    assert set(a) == set(b) and {n for n in a if a[n] != b[n]} <= {
        "xl/worksheets/sheet1.xml",
        "xl/workbook.xml",
    }


# ------------------------------------------------------------------ P
def _prepared(client: TestClient, tmp_path: Path) -> tuple[str, dict[str, Any]]:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    return ws, f


def _assert_clean(settings: Settings, ws: str) -> None:
    root = ws_root(settings.data_dir, ws)
    assert files_in(root / "staging") == []
    assert files_in(settings.export_dir) == []


def test_p_disk_full_while_publishing_leaves_no_partial_file(
    client: TestClient, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws, f = _prepared(client, tmp_path)

    def disk_full(fh: BinaryIO, chunk: bytes) -> None:
        fh.write(chunk[: len(chunk) // 3])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(LocalExportFiles, "_write_chunk", staticmethod(disk_full))
    exp = export(client, f["id"], mode="export_folder")
    assert exp["status"] == "failed" and exp["job"]["status"] == "failed"
    assert exp["error"]["code"] == "EXPORT_TARGET_INVALID" and exp["error"]["params"]["reason"] == "disk_full"
    _assert_clean(settings, ws)
    audit = client.get(f"{API}/audit", params={"workspaceId": ws, "eventType": "export.failed"}).json()
    assert len(audit["items"]) == 1 and audit["items"][0]["result"] == "failure"


def test_p_disk_full_while_staging_leaves_nothing(
    client: TestClient, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws, f = _prepared(client, tmp_path)

    def partial_copy(source: Path, staged: Path) -> None:
        staged.write_bytes(source.read_bytes()[:100])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(export_writer, "copy_file", partial_copy)
    for mode in ("download", "export_folder"):
        exp = export(client, f["id"], mode=mode)
        assert exp["status"] == "failed" and exp["error"]["params"]["reason"] == "disk_full"
    _assert_clean(settings, ws)
    assert files_in(ws_root(settings.data_dir, ws) / "exports") == []


def test_p_invalid_export_folder_fails_cleanly(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    ws, f = _prepared(client, tmp_path)
    folder = tmp_path / "out"
    assert client.put(f"{API}/settings/export-folder", json={"path": str(folder)}).status_code == 200
    folder.rmdir()
    folder.write_bytes(b"now a file")  # the folder became unusable after it was configured
    r = client.post(
        f"{API}/exports", json={"fileId": f["id"], "format": "xlsx", "target": {"mode": "export_folder"}}
    )
    assert r.status_code == 202
    wait_job(client, r.json()["jobId"])
    exp = client.get(f"{API}/exports/{r.json()['exportId']}").json()
    assert exp["status"] == "failed" and exp["error"]["code"] == "EXPORT_TARGET_INVALID"
    assert folder.read_bytes() == b"now a file"
    assert files_in(ws_root(settings.data_dir, ws) / "staging") == []


def test_p_damaged_version_fails_verification_and_publishes_nothing(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    ws, f = _prepared(client, tmp_path)
    version = current_version_file(settings.data_dir, ws, f)
    version.chmod(0o644)
    version.write_bytes(version.read_bytes()[:-10] + b"0123456789")  # bit rot / tampering
    for mode in ("download", "export_folder"):
        exp = export(client, f["id"], mode=mode)
        assert exp["status"] == "failed", exp
        assert exp["error"]["code"] == "EXPORT_VERIFICATION_FAILED"
        assert exp["error"]["params"]["check"] == "sha256_matches_version"
        assert exp["job"]["error"]["code"] == "EXPORT_VERIFICATION_FAILED"
    _assert_clean(settings, ws)
    assert files_in(ws_root(settings.data_dir, ws) / "exports") == []


def test_p_manifest_mismatch_fails_verification(
    client: TestClient, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws, f = _prepared(client, tmp_path)
    real = export_writer.ExcelEngine.inspect

    def lying_inspect(self: Any, *args: Any, **kwargs: Any) -> Any:
        result = real(self, *args, **kwargs)
        result.manifest["sheets"][0]["mergeCells"] = ["A1:B1"]  # as if a merge had been lost
        return result

    monkeypatch.setattr(export_writer.ExcelEngine, "inspect", lying_inspect)
    exp = export(client, f["id"], mode="export_folder")
    assert exp["error"]["code"] == "EXPORT_VERIFICATION_FAILED"
    assert exp["error"]["params"]["check"] == "manifest_equal"
    assert exp["error"]["params"]["paths"] == ["/sheets[0]/mergeCells[len]"]
    _assert_clean(settings, ws)


def test_p_name_taken_during_the_export_is_not_overwritten(
    client: TestClient, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ws, f = _prepared(client, tmp_path)
    target = settings.export_dir / "s-corrected-v1.xlsx"
    real = LocalExportFiles.publish

    def racing(
        self: LocalExportFiles, staged: Path, tgt: Path, sha: str, *, overwrite: bool, temp: Path
    ) -> bool:
        tgt.write_bytes(b"created by someone else meanwhile")
        return real(self, staged, tgt, sha, overwrite=overwrite, temp=temp)

    monkeypatch.setattr(LocalExportFiles, "publish", racing)
    exp = export(client, f["id"], mode="export_folder")
    assert exp["status"] == "failed" and exp["error"]["code"] == "CONFIRMATION_REQUIRED"
    assert target.read_bytes() == b"created by someone else meanwhile"
    assert files_in(settings.export_dir) == [target.name]


@pytest.mark.slow
def test_p_power_cut_during_publish_recovers(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    state_file = tmp_path / "state.json"
    _run_child(data_dir, "export", state_file, {})
    state = json.loads(state_file.read_text())
    folder = tmp_path / "exports"
    temps = [p for p in folder.iterdir() if p.name.endswith(".tmp")]
    assert len(temps) == 1 and temps[0].name.startswith(".s-corrected-v1.xlsx.")  # partial temp left
    assert not (folder / "s-corrected-v1.xlsx").exists()  # never a partial final file
    root = ws_root(data_dir, state["ws"])
    with sqlite3.connect(root / "workspace.db") as con:
        assert [r[0] for r in con.execute("SELECT status FROM export_jobs")] == ["verifying"]
    client, auth = _fresh_client(data_dir)
    with client:
        _login(client, auth)
        assert client.post(f"{API}/workspaces/{state['ws']}/open").status_code == 200
        assert files_in(folder) == []  # the temp file was removed by recovery
        assert files_in(root / "staging") == []
        listed = client.get(f"{API}/exports", params={"workspaceId": state["ws"]}).json()["items"]
        assert listed[0]["status"] == "failed" and listed[0]["error"]["code"] == "EXPORT_INTERRUPTED"
        ok = client.post(
            f"{API}/exports",
            json={"fileId": state["file"], "format": "xlsx", "target": {"mode": "export_folder"}},
        )
        wait_job(client, ok.json()["jobId"])
        assert files_in(folder) == ["s-corrected-v1.xlsx"]
