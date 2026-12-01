"""Grid endpoints: views (sort/filter/search), locate, search, history (API_CONTRACTS.md §6, §11)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.fixtures import factory
from tests.support import API, create_ws, edit, import_file, revision, save, worksheets


@pytest.fixture
def sheet(client: TestClient, tmp_path: Path) -> dict[str, Any]:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    sh = worksheets(client, f["id"])[0]
    return {"ws": ws, "file": f, "id": sh["id"]}


def _view(client: TestClient, sheet_id: str, **spec: Any) -> dict[str, Any]:
    r = client.post(f"{API}/worksheets/{sheet_id}/views", json=spec)
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def _block(client: TestClient, sheet_id: str, view_id: str, start: int = 0, end: int = 100) -> dict[str, Any]:
    r = client.get(f"{API}/worksheets/{sheet_id}/views/{view_id}/rows", params={"start": start, "end": end})
    assert r.status_code == 200, r.text
    data: dict[str, Any] = r.json()
    return data


def _col(block: dict[str, Any], col: int) -> list[str]:
    return [r["cells"][col - 1].get("raw", "") for r in block["rows"]]


def test_natural_view_includes_header(client: TestClient, sheet: dict[str, Any]) -> None:
    v = _view(client, sheet["id"])
    assert v["natural"] and v["rowCount"] == 6
    b = _block(client, sheet["id"], v["viewId"])
    assert [r["row"] for r in b["rows"]] == [1, 2, 3, 4, 5, 6] and b["rowCount"] == 6
    assert _block(client, sheet["id"], v["viewId"], 2, 4)["rows"][0]["row"] == 3


def test_sort_numbers_desc_excludes_header(client: TestClient, sheet: dict[str, Any]) -> None:
    v = _view(client, sheet["id"], sort=[{"col": 5, "desc": True}])
    assert not v["natural"] and v["rowCount"] == 5
    assert _col(_block(client, sheet["id"], v["viewId"]), 1) == ["1003", "1001", "1002", "1005", "1004"]
    asc = _view(client, sheet["id"], sort=[{"col": 2}])
    names = _col(_block(client, sheet["id"], asc["viewId"]), 2)
    assert names == sorted(names)


def test_filters_and_edited_only(client: TestClient, sheet: dict[str, Any]) -> None:
    v = _view(client, sheet["id"], filters=[{"col": 4, "op": "equals", "value": "الحاسوب"}])
    assert _col(_block(client, sheet["id"], v["viewId"]), 1) == ["1001", "1004"]
    v = _view(client, sheet["id"], filters=[{"col": 5, "op": "gte", "value": "1000"}])
    assert _col(_block(client, sheet["id"], v["viewId"]), 1) == ["1001", "1003"]
    v = _view(client, sheet["id"], filters=[{"col": 2, "op": "startsWith", "value": "عبد"}])
    assert _col(_block(client, sheet["id"], v["viewId"]), 1) == ["1005"]
    edit(client, sheet["ws"], sheet["id"], 4, 2, {"t": "s", "raw": "معدل"})
    v = _view(client, sheet["id"], editedOnly=True)
    b = _block(client, sheet["id"], v["viewId"])
    assert v["rowCount"] == 1 and b["rows"][0]["row"] == 4 and b["rows"][0]["edited"] == [2]
    (orig,) = b["rows"][0]["originals"]
    assert orig["col"] == 2 and orig["value"]["raw"] == factory.STUDENTS[2][1]


def test_view_search_filters_rows(client: TestClient, sheet: dict[str, Any]) -> None:
    v = _view(client, sheet["id"], search="الهندسة")
    assert _col(_block(client, sheet["id"], v["viewId"]), 1) == ["1002"]


def test_invalid_view_spec_rejected(client: TestClient, sheet: dict[str, Any]) -> None:
    r = client.post(
        f"{API}/worksheets/{sheet['id']}/views", json={"filters": [{"col": 5, "op": "gt", "value": "x"}]}
    )
    assert r.status_code == 422
    r = client.post(f"{API}/worksheets/{sheet['id']}/views", json={"sort": [{"col": 0}]})
    assert r.status_code == 422
    r = client.get(f"{API}/worksheets/{sheet['id']}/views/nope/rows")
    assert r.status_code == 404


def test_locate_in_natural_and_sorted_views(client: TestClient, sheet: dict[str, Any]) -> None:
    r = client.get(f"{API}/worksheets/{sheet['id']}/locate", params={"ref": "c4"})
    assert r.status_code == 200 and r.json()["row"] == 4 and r.json()["col"] == 3 and r.json()["ref"] == "C4"
    v = _view(client, sheet["id"], sort=[{"col": 5, "desc": True}])
    r = client.get(f"{API}/worksheets/{sheet['id']}/locate", params={"ref": "A4", "viewId": v["viewId"]})
    assert r.json()["viewIndex"] == 0  # 1003 has the largest amount
    r = client.get(f"{API}/worksheets/{sheet['id']}/locate", params={"ref": "A1", "viewId": v["viewId"]})
    assert "viewIndex" not in r.json()  # the header is not part of a sorted view
    r = client.get(f"{API}/worksheets/{sheet['id']}/locate", params={"ref": "ZZZZ1"})
    assert r.status_code == 422


def test_search_pages_through_hits(client: TestClient, sheet: dict[str, Any]) -> None:
    r = client.post(f"{API}/worksheets/{sheet['id']}/search", json={"q": "الحاسوب"})
    assert r.status_code == 200
    hits = r.json()["items"]
    assert [(h["row"], h["col"], h["ref"]) for h in hits] == [(2, 4, "D2"), (5, 4, "D5")]
    r = client.post(f"{API}/worksheets/{sheet['id']}/search", json={"q": "077", "limit": 2})
    page = r.json()
    assert len(page["items"]) == 2 and page["nextAfterRow"] == page["items"][-1]["row"]
    r = client.post(
        f"{API}/worksheets/{sheet['id']}/search",
        json={"q": "077", "afterRow": page["nextAfterRow"], "limit": 50},
    )
    assert [h["row"] for h in r.json()["items"]] == [4, 5, 6]
    assert client.post(f"{API}/worksheets/{sheet['id']}/search", json={"q": ""}).status_code == 422


def test_history_endpoints(client: TestClient, sheet: dict[str, Any]) -> None:
    ws = sheet["ws"]
    h = client.get(f"{API}/workspaces/{ws}/history")
    assert h.status_code == 200 and h.json()["canUndo"] is False and h.headers["etag"] == revision(client, ws)
    r = client.post(
        f"{API}/transactions/undo", json={"workspaceId": ws}, headers={"If-Match": revision(client, ws)}
    )
    assert r.status_code == 409 and r.json()["code"] == "NOTHING_TO_UNDO"
    assert r.json()["messageKey"] == "errors.history.empty"
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "x"})
    h = client.get(f"{API}/workspaces/{ws}/history").json()
    assert h["canUndo"] and h["undo"][0]["type"] == "cell_set" and h["undo"][0]["itemCount"] == 1
    assert client.post(f"{API}/transactions/undo", json={"workspaceId": ws}).status_code == 428
    stale = client.post(f"{API}/transactions/undo", json={"workspaceId": ws}, headers={"If-Match": '"1"'})
    assert stale.status_code == 412
    r = client.post(
        f"{API}/transactions/undo", json={"workspaceId": ws}, headers={"If-Match": revision(client, ws)}
    )
    assert r.status_code == 200 and r.headers["etag"] == revision(client, ws)
    h = client.get(f"{API}/workspaces/{ws}/history").json()
    assert not h["canUndo"] and h["canRedo"]
    # a new edit clears the redo stack
    edit(client, ws, sheet["id"], 3, 2, {"t": "s", "raw": "y"})
    assert client.get(f"{API}/workspaces/{ws}/history").json()["canRedo"] is False


def test_history_marks_saved_operations(client: TestClient, sheet: dict[str, Any]) -> None:
    ws = sheet["ws"]
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "x"})
    assert save(client, sheet["file"]["id"])["status"] == "succeeded"
    h = client.get(f"{API}/workspaces/{ws}/history").json()
    assert h["undo"][0]["saved"] is True


def test_restore_original_rejects_xls_and_unchanged(
    client: TestClient, tmp_path: Path, sheet: dict[str, Any]
) -> None:
    ws = sheet["ws"]
    r = client.post(
        f"{API}/files/{sheet['file']['id']}/restore-original",
        json={"confirm": True},
        headers={"If-Match": revision(client, ws)},
    )
    assert r.status_code == 422 and r.json()["params"]["reason"] == "no_changes"
    assert (
        client.post(f"{API}/files/{sheet['file']['id']}/restore-original", json={"confirm": True}).status_code
        == 428
    )


def test_search_ignores_arabic_spelling_variants(client: TestClient, sheet: dict[str, Any]) -> None:
    # STUDENTS: "إبراهيم خالد أحمد" (row 4), "آمنة سعيد ناصر" (row 5)
    for q, row in (("ابراهيم", 4), ("امنة", 5), ("إبْرَاهِيم", 4)):
        r = client.post(f"{API}/worksheets/{sheet['id']}/search", json={"q": q})
        assert [h["row"] for h in r.json()["items"]] == [row], q
    v = _view(client, sheet["id"], search="احمد")
    assert sorted(_col(_block(client, sheet["id"], v["viewId"]), 1)) == ["1001", "1003"]


def test_views_on_header_only_csv(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    src = tmp_path / "empty.csv"
    src.write_text("a,b,c\n", encoding="utf-8")
    f = import_file(client, ws, src)
    sh = worksheets(client, f["id"])[0]
    natural = _view(client, sh["id"])
    assert natural["rowCount"] == 1 and len(_block(client, sh["id"], natural["viewId"], 0, 50)["rows"]) == 1
    sorted_view = _view(client, sh["id"], sort=[{"col": 1}])
    assert sorted_view["rowCount"] == 0
    assert _block(client, sh["id"], sorted_view["viewId"], 0, 50)["rows"] == []
    r = client.post(f"{API}/worksheets/{sh['id']}/search", json={"q": "zzz"})
    assert r.json() == {"items": []}
