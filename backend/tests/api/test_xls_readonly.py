"""Legacy XLS (EXCEL_PRESERVATION.md §7.4): imported read-only, values decoded, edits/saves refused."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.fixtures.xls_builder import legacy_students, write_xls
from tests.support import (
    API,
    cell_set,
    create_ws,
    import_file,
    record_uid,
    rows,
    upload,
    wait_job,
    worksheets,
)


def test_xls_import_is_read_only_with_correct_values(client: TestClient, tmp_path: Path) -> None:
    ws_id = create_ws(client)
    file = import_file(client, ws_id, legacy_students(tmp_path / "legacy.xls"))
    assert file["format"] == "xls"
    sheets = worksheets(client, file["id"])
    assert [s["name"] for s in sheets] == ["الطلاب", "Notes"]
    students = sheets[0]
    assert students["headerRow"] == 1
    got = {r["row"]: r["cells"] for r in rows(client, students["id"])}
    assert got[2][1] == {"t": "s", "raw": "أحمد علي"}
    assert got[2][2]["t"] == "n" and got[2][2]["raw"] == "150.5"
    assert got[2][3]["t"] == "d" and got[2][3]["raw"] == "2024-03-01"
    assert got[2][4]["t"] == "b" and got[2][4]["raw"] == "1"
    assert got[4][3] is None or got[4][3]["t"] == "z"

    risk = client.get(f"{API}/workbooks/{file['id']}/risk").json()
    assert risk["compatibility"] == "read_only"
    assert [(f["feature"], f["cellEdit"]) for f in risk["features"]] == [("READ_ONLY_FORMAT", "BLOCK")]

    uid = record_uid(client, students["id"], 2)
    r = cell_set(client, ws_id, [(uid, 2, {"t": "s", "raw": "x"})])
    assert r.status_code == 409, r.text
    assert r.json()["code"] in ("PRESERVATION_RISK_BLOCKED", "FILE_NOT_EDITABLE")

    r = client.post(f"{API}/files/{file['id']}/save")
    assert r.status_code == 409, r.text


def test_truncated_xls_header_is_rejected_as_corrupt(client: TestClient, tmp_path: Path) -> None:
    good = write_xls(tmp_path / "g.xls", [("S", [["a"], [1]])])
    bad = tmp_path / "broken.xls"
    bad.write_bytes(good.read_bytes()[:1100])
    r = upload(client, create_ws(client), bad)
    body = r.json()
    rejected = body.get("rejected") or [body]
    assert rejected[0]["code"] == "CORRUPT_FILE", body


def test_xls_with_damaged_stream_fails_import_cleanly(client: TestClient, tmp_path: Path) -> None:
    good = write_xls(tmp_path / "g.xls", [("S", [["a"], [1]])]).read_bytes()
    bad = tmp_path / "damaged.xls"
    # Keep header, FAT and directory; overwrite the Workbook stream with garbage.
    bad.write_bytes(good[:1536] + b"\xff" * (len(good) - 1536))
    ws_id = create_ws(client)
    r = upload(client, ws_id, bad)
    assert r.status_code == 202, r.text
    wait_job(client, r.json()["jobId"])  # the batch job finishes; the file itself is marked failed
    f = client.get(f"{API}/files/{r.json()['files'][0]['id']}").json()
    assert f["status"] == "failed" and f["error"]["code"] == "CORRUPT_FILE", f
