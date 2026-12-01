"""HTTP helpers shared by the Phase 3 API/integrity tests."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from httpx2 import Response

API = "/api/v1"
TERMINAL = {"succeeded", "failed", "cancelled", "interrupted"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wait_job(client: TestClient, job_id: str, timeout: float = 60) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        job: dict[str, Any] = client.get(f"{API}/jobs/{job_id}").json()
        if job["status"] in TERMINAL:
            return job
        if time.monotonic() > deadline:
            raise AssertionError(f"job did not finish: {job}")
        time.sleep(0.02)


def create_ws(client: TestClient, name: str = "W") -> str:
    r = client.post(f"{API}/workspaces", json={"name": name})
    assert r.status_code == 201, r.text
    ws_id: str = r.json()["id"]
    return ws_id


def ws_root(data_dir: Path, ws_id: str) -> Path:
    return data_dir / "workspaces" / ws_id


def upload(client: TestClient, ws_id: str, *paths: Path, names: list[str] | None = None) -> Response:
    handles = [p.open("rb") for p in paths]
    try:
        files = [
            ("files", ((names[i] if names else p.name), fh, "application/octet-stream"))
            for i, (p, fh) in enumerate(zip(paths, handles, strict=True))
        ]
        return client.post(f"{API}/workspaces/{ws_id}/files", files=files)
    finally:
        for fh in handles:
            fh.close()


def import_file(client: TestClient, ws_id: str, path: Path, name: str | None = None) -> dict[str, Any]:
    r = upload(client, ws_id, path, names=[name] if name else None)
    assert r.status_code == 202, r.text
    body = r.json()
    job = wait_job(client, body["jobId"])
    assert job["status"] == "succeeded", job
    file: dict[str, Any] = client.get(f"{API}/files/{body['files'][0]['id']}").json()
    return file


def worksheets(client: TestClient, file_id: str) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = client.get(f"{API}/workbooks/{file_id}/worksheets").json()
    return data


def rows(client: TestClient, worksheet_id: str, start: int = 1, end: int = 500) -> list[dict[str, Any]]:
    r = client.get(f"{API}/worksheets/{worksheet_id}/rows", params={"startRow": start, "endRow": end})
    assert r.status_code == 200, r.text
    data: list[dict[str, Any]] = r.json()["rows"]
    return data


def record_uid(client: TestClient, worksheet_id: str, row: int) -> str:
    found = [r for r in rows(client, worksheet_id, row, row) if r["row"] == row]
    assert found, f"row {row} has no record"
    uid: str = found[0]["recordUid"]
    return uid


def revision(client: TestClient, ws_id: str) -> str:
    return client.get(f"{API}/workspaces/{ws_id}").headers["etag"]


def cell_set(
    client: TestClient,
    ws_id: str,
    items: list[tuple[str, int, dict[str, Any]]],
    ack: list[str] | None = None,
    if_match: str | None = None,
) -> Response:
    body = {
        "workspaceId": ws_id,
        "type": "cell_set",
        "items": [{"recordUid": u, "col": c, "newValue": v} for u, c, v in items],
        "acknowledgedRisks": ack or [],
    }
    return client.post(
        f"{API}/operations", json=body, headers={"If-Match": if_match or revision(client, ws_id)}
    )


def edit(
    client: TestClient, ws_id: str, worksheet_id: str, row: int, col: int, value: dict[str, Any]
) -> None:
    """cell_set on one cell, acknowledging any WARN risk; fails the test on refusal."""
    uid = record_uid(client, worksheet_id, row)
    r = cell_set(client, ws_id, [(uid, col, value)])
    if r.status_code == 409 and r.json()["code"] == "CONFIRMATION_REQUIRED":
        codes = sorted({x["code"] for x in r.json()["params"]["risks"]})
        r = cell_set(client, ws_id, [(uid, col, value)], ack=codes)
    assert r.status_code == 200, r.text


def save(client: TestClient, file_id: str) -> dict[str, Any]:
    r = client.post(f"{API}/files/{file_id}/save")
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["jobId"])
    job["saveId"] = r.json()["saveId"]
    return job


def current_version_file(data_dir: Path, ws_id: str, file: dict[str, Any]) -> Path:
    v = file["currentVersion"]
    path = ws_root(data_dir, ws_id) / "versions" / file["id"] / f"v{v['versionNo']:04d}.{file['format']}"
    assert path.exists(), path
    return path
