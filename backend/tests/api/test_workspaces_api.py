"""Workspaces / jobs / audit endpoints (API_CONTRACTS §1, §5, §12)."""

import time
from typing import Any

from fastapi.testclient import TestClient

API = "/api/v1"


def _create(client: TestClient, name: str = "مساحة") -> dict[str, Any]:
    r = client.post(f"{API}/workspaces", json={"name": name})
    assert r.status_code == 201, r.text
    assert r.headers["etag"] == '"0"' and r.headers["location"].endswith(r.json()["id"])
    body: dict[str, Any] = r.json()
    return body


def test_crud_with_etag_and_preconditions(client: TestClient) -> None:
    ws = _create(client, "  الطلاب  ")
    assert ws["name"] == "الطلاب" and ws["status"] == "active" and ws["revision"] == 0
    url = f"{API}/workspaces/{ws['id']}"
    assert client.patch(url, json={"name": "B"}).json()["code"] == "PRECONDITION_REQUIRED"
    assert client.patch(url, json={"name": "B"}).status_code == 428
    stale = client.patch(url, json={"name": "B"}, headers={"If-Match": '"7"'})
    assert stale.status_code == 412 and stale.json()["params"]["currentRevision"] == 0
    assert stale.headers["etag"] == '"0"'
    assert client.patch(url, json={"name": "B"}, headers={"If-Match": "nonsense"}).status_code == 422
    ok = client.patch(url, json={"name": "B"}, headers={"If-Match": '"0"'})
    assert ok.status_code == 200 and ok.json()["revision"] == 1 and ok.headers["etag"] == '"1"'
    archived = client.patch(url, json={"archived": True}, headers={"If-Match": '"1"'})
    assert archived.json()["status"] == "archived"
    listed = client.get(f"{API}/workspaces", params={"status": "archived"}).json()
    assert [w["id"] for w in listed["items"]] == [ws["id"]]
    assert client.get(f"{API}/workspaces", params={"status": "active"}).json()["items"] == []


def test_duplicate_and_invalid_names(client: TestClient) -> None:
    _create(client, "A")
    dup = client.post(f"{API}/workspaces", json={"name": " A "})
    assert dup.status_code == 409 and dup.json()["code"] == "WORKSPACE_NAME_TAKEN"
    bad = client.post(f"{API}/workspaces", json={"name": "a\u200bb"})
    assert bad.status_code == 422 and bad.json()["code"] == "VALIDATION_ERROR"
    missing = client.post(f"{API}/workspaces", json={"nombre": "secret-value"})
    assert missing.status_code == 422 and "secret-value" not in missing.text  # inputs never echoed


def test_list_pagination(client: TestClient) -> None:
    ids = [_create(client, f"W{i}")["id"] for i in range(5)]
    first = client.get(f"{API}/workspaces", params={"limit": 2}).json()
    second = client.get(f"{API}/workspaces", params={"limit": 2, "cursor": first["nextCursor"]}).json()
    third = client.get(f"{API}/workspaces", params={"limit": 2, "cursor": second["nextCursor"]}).json()
    got = [w["id"] for p in (first, second, third) for w in p["items"]]
    assert got == sorted(ids) and third["nextCursor"] is None
    assert client.get(f"{API}/workspaces", params={"limit": 501}).status_code == 422


def test_open_returns_recovery_report(client: TestClient) -> None:
    ws = _create(client)
    r = client.post(f"{API}/workspaces/{ws['id']}/open")
    assert r.status_code == 200
    assert r.json()["recovery"] == {
        "migratedFrom": None,
        "migratedTo": "w0005",
        "interruptedJobs": [],
        "quickCheckOk": True,
        "abortedSaves": [],
        "interruptedImports": [],
    }
    assert client.post(f"{API}/workspaces/01UNKNOWN/open").status_code == 404


def test_integrity_job_and_polling(client: TestClient) -> None:
    ws = _create(client)
    r = client.post(f"{API}/workspaces/{ws['id']}/integrity-check")
    assert r.status_code == 202
    job_id = r.json()["jobId"]
    assert r.headers["location"] == f"{API}/jobs/{job_id}"
    for _ in range(200):
        job = client.get(f"{API}/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.02)
    assert job["status"] == "succeeded" and job["workspaceId"] == ws["id"]
    assert job["result"]["ok"] is True and job["result"]["auditChain"]["valid"] is True
    cancel = client.post(f"{API}/jobs/{job_id}/cancel")
    assert cancel.status_code == 409 and cancel.json()["code"] == "JOB_NOT_CANCELLABLE"
    assert client.get(f"{API}/jobs/01UNKNOWN").status_code == 404


def test_audit_view_and_verify(client: TestClient) -> None:
    ws = _create(client, "A")
    client.patch(f"{API}/workspaces/{ws['id']}", json={"name": "B"}, headers={"If-Match": '"0"'})
    page = client.get(f"{API}/audit", params={"workspaceId": ws["id"], "limit": 1}).json()
    assert page["items"][0]["eventType"] == "workspace.renamed"
    assert page["items"][0]["oldValue"] == {"t": "s", "raw": "A"}
    nxt = client.get(f"{API}/audit", params={"workspaceId": ws["id"], "cursor": page["nextCursor"]}).json()
    assert [e["eventType"] for e in nxt["items"]] == ["workspace.created"]
    assert client.get(f"{API}/audit", params={"workspaceId": ws["id"], "cursor": "x"}).status_code == 422
    verify = client.post(f"{API}/audit/verify", json={"workspaceId": ws["id"]}).json()
    assert verify == {"valid": True, "checked": 2, "firstBrokenSeq": None}
    assert client.get(f"{API}/audit", params={"workspaceId": "01UNKNOWN"}).status_code == 404


def test_shutdown_calls_launcher_callback(client: TestClient) -> None:
    calls: list[bool] = []
    client.app.state.request_shutdown = lambda: calls.append(True)  # type: ignore[attr-defined]
    assert client.post(f"{API}/system/shutdown").status_code == 202 and calls == [True]
