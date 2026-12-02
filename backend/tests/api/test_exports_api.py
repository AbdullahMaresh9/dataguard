"""Exports (API_CONTRACTS.md §12, SRS FR-12.03/.04/.05): download, export folder, naming, overwrite
confirmation, unsaved changes, format rules, XLS conversion, path guard, audit."""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from tests.fixtures import factory
from tests.fixtures.xls_builder import legacy_students
from tests.support import (
    API,
    create_ws,
    current_version_file,
    edit,
    import_file,
    revision,
    save,
    sha256,
    wait_job,
    worksheets,
)


def start_export(
    client: TestClient,
    file_id: str,
    fmt: str = "xlsx",
    mode: str = "download",
    **extra: Any,
) -> Any:
    return client.post(
        f"{API}/exports", json={"fileId": file_id, "format": fmt, "target": {"mode": mode}, **extra}
    )


def run_export(
    client: TestClient, file_id: str, fmt: str = "xlsx", mode: str = "download", **extra: Any
) -> dict[str, Any]:
    r = start_export(client, file_id, fmt, mode, **extra)
    assert r.status_code == 202, r.text
    assert r.headers["location"].endswith(f"/exports/{r.json()['exportId']}")
    wait_job(client, r.json()["jobId"])
    return dict(client.get(f"{API}/exports/{r.json()['exportId']}").json())


def edited_and_saved(
    client: TestClient, tmp_path: Path, builder: Any = factory.normal_students
) -> tuple[str, dict[str, Any]]:
    ws = create_ws(client)
    f = import_file(client, ws, builder(tmp_path / "src.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "اسم مصحح"})
    assert save(client, f["id"])["status"] == "succeeded"
    return ws, client.get(f"{API}/files/{f['id']}").json()


def test_download_is_a_verified_copy_of_the_saved_version(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    ws, f = edited_and_saved(client, tmp_path)
    exp = run_export(client, f["id"])
    assert exp["status"] == "completed" and exp["downloadable"] is True
    assert exp["exportType"] == "corrected_workbook" and exp["sourceVersionNo"] == 2
    assert exp["fileName"] == "src-corrected-v2.xlsx"
    version = current_version_file(settings.data_dir, ws, f)
    assert exp["sha256"] == sha256(version) == f["currentVersion"]["sha256"]
    checks = exp["verification"]["checks"]
    for c in ("sha256_matches_version", "container_safe", "manifest_equal", "independent_reopen"):
        assert c in checks
    r = client.get(f"{API}/exports/{exp['id']}/download")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml")
    assert "filename*=UTF-8''src-corrected-v2.xlsx" in r.headers["content-disposition"]
    assert r.content == version.read_bytes()
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert wb.worksheets[0]["B2"].value == "اسم مصحح"
    # the job result and the audit trail
    audit = client.get(f"{API}/audit", params={"workspaceId": ws, "eventType": "export.completed"}).json()
    assert len(audit["items"]) == 1 and audit["items"][0]["fileId"] == f["id"]
    assert audit["items"][0]["detail"]["exportId"] == exp["id"]


def test_arabic_name_and_custom_name_are_sanitised(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    src = factory.normal_students(tmp_path / "طلاب 2026.xlsx")
    f = import_file(client, ws, src)
    exp = run_export(client, f["id"])
    assert exp["fileName"] == "طلاب 2026-corrected-v1.xlsx"
    r = client.get(f"{API}/exports/{exp['id']}/download")
    disposition = r.headers["content-disposition"]
    assert unquote(disposition.split("filename*=UTF-8''")[1]) == "طلاب 2026-corrected-v1.xlsx"
    assert 'filename="' in disposition  # ASCII fallback for old clients
    exp2 = run_export(client, f["id"], fileName="../..\\evil:name?.xlsm")
    assert exp2["fileName"] == "_.._evil_name_.xlsx"  # one path component, the file's own extension
    exp3 = run_export(client, f["id"], fileName="CON")
    assert exp3["fileName"] == "_CON.xlsx"


def test_unsaved_changes_block_the_export(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "x"})
    r = start_export(client, f["id"])
    assert r.status_code == 409 and r.json()["code"] == "UNSAVED_CHANGES"
    assert r.json()["params"]["pendingChanges"] == 1


def test_format_must_be_the_original_format(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    xlsm = import_file(client, ws, factory.macro_xlsm(tmp_path / "m.xlsm", tmp_path))
    r = start_export(client, xlsm["id"], "xlsx")  # XLSM → XLSX would drop or break the macros
    assert r.status_code == 422 and r.json()["params"]["reason"] == "format_not_allowed"
    assert r.json()["params"]["expected"] == "xlsm"
    csv = import_file(client, ws, factory.csv_file(tmp_path / "c.csv"))
    assert start_export(client, csv["id"], "xlsx").status_code == 422
    exp = run_export(client, csv["id"], "csv")
    assert exp["status"] == "completed" and "csv_decodes" in exp["verification"]["checks"]
    assert exp["fileName"].endswith(".csv")


def test_xls_is_converted_to_xlsx_values_only(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, legacy_students(tmp_path / "legacy.xls"))
    assert start_export(client, f["id"], "xls").status_code == 422  # not a valid format at all
    assert start_export(client, f["id"], "csv").status_code == 422
    exp = run_export(client, f["id"], "xlsx")
    assert exp["status"] == "completed", exp
    assert exp["exportType"] == "xls_converted" and exp["fileName"] == "legacy-corrected-v1.xlsx"
    assert exp["verification"]["valuesOnly"] is True and "cell_values" in exp["verification"]["checks"]
    data = client.get(f"{API}/exports/{exp['id']}/download").content
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["الطلاب", "Notes"]
    ws1 = wb["الطلاب"]
    assert ws1["B2"].value == "أحمد علي" and ws1["C2"].value == 150.5 and ws1["E2"].value is True
    assert ws1["D2"].value.date().isoformat() == "2024-03-01" and ws1["D2"].number_format == "yyyy-mm-dd"
    assert ws1["A2"].value == "1001" and ws1["A2"].data_type == "s"  # identifiers stay text
    assert wb["Notes"]["A2"].value == 7


def test_export_folder_publish_and_overwrite_confirmation(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    ws, f = edited_and_saved(client, tmp_path)
    folder = client.get(f"{API}/settings/export-folder").json()
    assert folder == {"path": str(settings.export_dir), "isDefault": True}
    exp = run_export(client, f["id"], mode="export_folder")
    target = settings.export_dir / "src-corrected-v2.xlsx"
    assert exp["status"] == "completed" and exp["targetPath"] == str(target.resolve())
    assert exp["downloadable"] is False and exp["overwritten"] is False
    assert sha256(target) == exp["sha256"]
    assert sorted(p.name for p in settings.export_dir.iterdir()) == [target.name]  # no temp left
    # same name again: explicit confirmation required (FR-12.05)
    r = start_export(client, f["id"], mode="export_folder")
    assert r.status_code == 409 and r.json()["code"] == "CONFIRMATION_REQUIRED"
    assert r.json()["params"] == {"reason": "target_exists", "fileName": target.name}
    target.write_bytes(b"user file")
    exp2 = run_export(client, f["id"], mode="export_folder", overwrite=True)
    assert exp2["status"] == "completed" and exp2["overwritten"] is True
    assert sha256(target) == exp["sha256"]
    audit = client.get(f"{API}/audit", params={"workspaceId": ws, "eventType": "export.*"}).json()
    assert [e["reason"] for e in audit["items"]] == ["overwrite_confirmed", None]
    # a download of an export-folder export is not offered
    r = client.get(f"{API}/exports/{exp2['id']}/download")
    assert r.status_code == 409 and r.json()["code"] == "EXPORT_NOT_READY"


def test_export_folder_setting_path_guard(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    put = lambda path: client.put(f"{API}/settings/export-folder", json={"path": path})  # noqa: E731
    assert put("relative/folder").status_code == 403
    assert put(str(tmp_path / "a" / ".." / "b")).json()["code"] == "PATH_NOT_ALLOWED"
    r = put(str(settings.data_dir / "inside"))
    assert r.status_code == 422 and r.json()["params"]["reason"] == "inside_app_data"
    a_file = tmp_path / "plain.txt"
    a_file.write_text("x")
    r = put(str(a_file))
    assert r.status_code == 422 and r.json()["code"] == "EXPORT_TARGET_INVALID"
    good = tmp_path / "مجلد التصدير"
    r = put(str(good))
    assert r.status_code == 200 and r.json() == {"path": str(good.resolve()), "isDefault": False}
    assert good.is_dir() and not any(good.iterdir())  # the write probe was removed
    assert client.get(f"{API}/settings/export-folder").json()["path"] == str(good.resolve())
    assert put(None).json()["isDefault"] is True


@pytest.mark.skipif(os.name != "posix", reason="symlinks need privileges on Windows")
def test_symlink_in_export_folder_cannot_escape(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    _ws, f = edited_and_saved(client, tmp_path)
    outside = tmp_path / "outside.xlsx"
    outside.write_bytes(b"precious")
    settings.export_dir.mkdir(parents=True)
    (settings.export_dir / "src-corrected-v2.xlsx").symlink_to(outside)
    r = start_export(client, f["id"], mode="export_folder", overwrite=True)
    assert r.status_code == 403 and r.json()["code"] == "PATH_NOT_ALLOWED"
    assert outside.read_bytes() == b"precious"


def test_get_list_and_errors(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    assert client.get(f"{API}/exports/nope").status_code == 404
    assert start_export(client, "nope").status_code == 404
    e1 = run_export(client, f["id"])
    e2 = run_export(client, f["id"], fileName="ثاني")
    listed = client.get(f"{API}/exports", params={"workspaceId": ws}).json()["items"]
    assert [e["id"] for e in listed] == [e2["id"], e1["id"]]
    by_file = client.get(f"{API}/exports", params={"workspaceId": ws, "fileId": f["id"]}).json()["items"]
    assert len(by_file) == 2
    assert client.get(f"{API}/exports", params={"workspaceId": "missing"}).status_code == 404


def test_undo_after_export_leaves_the_exported_file_alone(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    ws, f = edited_and_saved(client, tmp_path)
    exp = run_export(client, f["id"], mode="export_folder")
    target = Path(exp["targetPath"])
    before = target.read_bytes()
    r = client.post(
        f"{API}/transactions/undo", json={"workspaceId": ws}, headers={"If-Match": revision(client, ws)}
    )
    assert r.status_code == 200, r.text
    assert save(client, f["id"])["status"] == "succeeded"
    assert target.read_bytes() == before
    again = client.get(f"{API}/exports/{exp['id']}").json()
    assert again["status"] == "completed" and again["sha256"] == exp["sha256"]


def test_old_download_copies_are_cleaned_up(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    from app.application.use_cases import exports as mod

    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    keep, mod.KEEP_DOWNLOADS = mod.KEEP_DOWNLOADS, 2
    try:
        ids = [run_export(client, f["id"])["id"] for _ in range(3)]
    finally:
        mod.KEEP_DOWNLOADS = keep
    first = client.get(f"{API}/exports/{ids[0]}").json()
    assert first["downloadable"] is False
    assert client.get(f"{API}/exports/{ids[0]}/download").status_code == 409
    assert client.get(f"{API}/exports/{ids[2]}/download").status_code == 200
    stored = sorted(p.name for p in (settings.data_dir / "workspaces" / ws / "exports").iterdir())
    assert stored == sorted(f"{i}.xlsx" for i in ids[1:])


def test_xlsm_export_keeps_vba_bytes(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    src = factory.macro_xlsm(tmp_path / "m.xlsm", tmp_path)
    f = import_file(client, ws, src)
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 1, {"t": "s", "raw": "edited"})
    assert save(client, f["id"])["status"] == "succeeded"
    exp = run_export(client, f["id"], "xlsm")
    assert exp["status"] == "completed" and exp["verification"]["vbaPreserved"] is True
    data = client.get(f"{API}/exports/{exp['id']}/download").content
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(io.BytesIO(data)) as b:
        assert a.read("xl/vbaProject.bin") == b.read("xl/vbaProject.bin")
        assert b"macroEnabled.main+xml" in b.read("[Content_Types].xml")
