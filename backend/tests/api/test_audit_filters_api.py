"""Audit log page (FR-14.03, API_CONTRACTS.md §12): filters, event types, chain verification after exports."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.fixtures import factory
from tests.support import API, create_ws, edit, import_file, save, wait_job, worksheets


def _audit(client: TestClient, ws: str, **params: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor = None
    while True:
        q = {"workspaceId": ws, "limit": 50, **params, **({"cursor": cursor} if cursor else {})}
        r = client.get(f"{API}/audit", params=q)
        assert r.status_code == 200, r.text
        body = r.json()
        items += body["items"]
        cursor = body["nextCursor"]
        if not cursor:
            return items


def _history(client: TestClient, tmp_path: Path) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """A workspace with two files, an edit + save on the first and an export of it."""
    ws = create_ws(client)
    f1 = import_file(client, ws, factory.normal_students(tmp_path / "a.xlsx"))
    f2 = import_file(client, ws, factory.formulas(tmp_path / "b.xlsx"))
    sheet = worksheets(client, f1["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "معدل"})
    assert save(client, f1["id"])["status"] == "succeeded"
    r = client.post(
        f"{API}/exports", json={"fileId": f1["id"], "format": "xlsx", "target": {"mode": "download"}}
    )
    assert wait_job(client, r.json()["jobId"])["status"] == "succeeded"
    return ws, f1, f2


def test_filters_by_file_event_type_operation_and_date(client: TestClient, tmp_path: Path) -> None:
    ws, f1, f2 = _history(client, tmp_path)
    everything = _audit(client, ws)
    assert [e["seq"] for e in everything] == sorted((e["seq"] for e in everything), reverse=True)

    by_file = _audit(client, ws, fileId=f2["id"])
    assert by_file and all(e["fileId"] == f2["id"] for e in by_file)
    assert len(by_file) == sum(1 for e in everything if e["fileId"] == f2["id"])

    exported = _audit(client, ws, eventType="export.completed")
    assert len(exported) == 1 and exported[0]["fileId"] == f1["id"]
    assert exported[0]["detail"]["exportId"] and exported[0]["detail"]["format"] == "xlsx"
    prefix = _audit(client, ws, eventType="export.*")
    assert [e["id"] for e in prefix] == [e["id"] for e in exported]
    files = _audit(client, ws, eventType="file.*")
    assert files and all(e["eventType"].startswith("file.") for e in files)
    assert _audit(client, ws, eventType="file") == []  # exact match without a wildcard

    op = next(e for e in everything if e["operationId"])
    by_op = _audit(client, ws, operationId=op["operationId"])
    assert by_op and all(e["operationId"] == op["operationId"] for e in by_op)

    combined = _audit(client, ws, fileId=f1["id"], eventType="export.*")
    assert [e["id"] for e in combined] == [e["id"] for e in exported]

    today = datetime.now(UTC).date()
    assert len(_audit(client, ws, **{"from": today.isoformat(), "to": today.isoformat()})) == len(everything)
    tomorrow = (today + timedelta(days=1)).isoformat()
    assert _audit(client, ws, **{"from": tomorrow}) == []
    assert _audit(client, ws, to=(today - timedelta(days=1)).isoformat()) == []
    middle = everything[len(everything) // 2]
    upto = _audit(client, ws, to=middle["at"])
    assert all(e["at"] <= middle["at"] for e in upto) and middle["id"] in {e["id"] for e in upto}
    since = _audit(client, ws, **{"from": middle["at"]})
    assert all(e["at"] >= middle["at"] for e in since) and middle["id"] in {e["id"] for e in since}


def test_filtered_pages_use_cursors(client: TestClient, tmp_path: Path) -> None:
    ws, _f1, _f2 = _history(client, tmp_path)
    files = _audit(client, ws, eventType="file.*")
    first = client.get(f"{API}/audit", params={"workspaceId": ws, "eventType": "file.*", "limit": 1}).json()
    assert [e["id"] for e in first["items"]] == [files[0]["id"]] and first["nextCursor"]
    nxt = client.get(
        f"{API}/audit",
        params={"workspaceId": ws, "eventType": "file.*", "limit": 1, "cursor": first["nextCursor"]},
    ).json()
    assert [e["id"] for e in nxt["items"]] == [files[1]["id"]]


def test_bad_filters_are_rejected(client: TestClient) -> None:
    ws = create_ws(client)
    cases = [
        ({"from": "yesterday"}, "from"),
        ({"to": "2026-02-30"}, "to"),
        ({"from": "2026-12-02", "to": "2026-12-01"}, "from"),
        ({"eventType": "file.%"}, "eventType"),
        ({"eventType": "*"}, "eventType"),
    ]
    for params, param in cases:
        r = client.get(f"{API}/audit", params={"workspaceId": ws, **params})
        assert r.status_code == 422, (params, r.text)
        assert r.json()["code"] == "VALIDATION_ERROR" and r.json()["params"]["param"] == param
    # like-wildcards are literal: '_' in a prefix does not match any character
    assert (
        client.get(f"{API}/audit", params={"workspaceId": ws, "eventType": "work_pace.*"}).json()["items"]
        == []
    )


def test_event_types_list_and_verify(client: TestClient, tmp_path: Path) -> None:
    ws, _f1, _f2 = _history(client, tmp_path)
    r = client.get(f"{API}/audit/event-types", params={"workspaceId": ws})
    assert r.status_code == 200
    types = r.json()["items"]
    assert types == sorted(types) and len(types) == len(set(types))
    assert {"workspace.created", "file.imported", "export.completed"} <= set(types)
    assert client.get(f"{API}/audit/event-types", params={"workspaceId": "01UNKNOWN"}).status_code == 404
    verify = client.post(f"{API}/audit/verify", json={"workspaceId": ws}).json()
    assert verify["valid"] is True and verify["checked"] == len(_audit(client, ws))
    assert verify["firstBrokenSeq"] is None
