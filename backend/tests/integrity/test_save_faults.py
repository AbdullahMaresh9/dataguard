"""TEST G-prime (single-file save + failures) and Q (recovery after a kill during import/save)."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.application.use_cases.save import FAULT_POINTS
from app.core.config import Settings
from app.core.container import FAULT_ENV
from app.domain.errors import VerificationFailedError
from app.infrastructure.excel import engine
from app.main import create_app
from app.security.tokens import CSRF_COOKIE, CSRF_HEADER, SessionAuthority
from tests.fixtures import factory
from tests.support import API, create_ws, edit, import_file, save, sha256, worksheets, ws_root

pytestmark = pytest.mark.integrity
BACKEND = Path(__file__).resolve().parents[2]


class InjectedFault(RuntimeError):
    pass


def _fault_at(point: str) -> Callable[[str], None]:
    def hook(current: str) -> None:
        if current == point:
            raise InjectedFault(point)

    return hook


def _files_on_disk(root: Path, folder: str) -> list[str]:
    base = root / folder
    return (
        sorted(p.relative_to(root).as_posix() for p in base.rglob("*") if p.is_file())
        if base.exists()
        else []
    )


def _journal(root: Path) -> list[tuple[str, str]]:
    with sqlite3.connect(root / "workspace.db") as con:
        return list(con.execute("SELECT id, state FROM save_journal ORDER BY created_at"))


def _assert_untouched(client: TestClient, root: Path, file_before: dict[str, Any], v1_sha: str) -> None:
    f = client.get(f"{API}/files/{file_before['id']}").json()
    assert f["currentVersion"] == file_before["currentVersion"]  # pointer on the previous version
    assert f["pendingChanges"] == 2  # pending operations kept, can be saved again
    v1 = root / "versions" / f["id"] / "v0001.xlsx"
    assert sha256(v1) == v1_sha
    assert _files_on_disk(root, "versions") == [f"versions/{f['id']}/v0001.xlsx"]  # no orphan version
    assert _files_on_disk(root, "staging") == []  # no temp file left
    with sqlite3.connect(root / "workspace.db") as con:
        manifests = {r[0] for r in con.execute("SELECT relpath FROM workbook_manifests")}
    assert set(_files_on_disk(root, "manifests")) == manifests


def _prepare(client: TestClient, settings: Settings, tmp_path: Path) -> tuple[str, dict[str, Any], Path, str]:
    ws = create_ws(client)
    f = import_file(client, ws, factory.normal_students(tmp_path / "s.xlsx"))
    sheet = worksheets(client, f["id"])[0]
    edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "تعديل"})
    edit(client, ws, sheet["id"], 3, 5, {"t": "n", "raw": "42"})
    root = ws_root(settings.data_dir, ws)
    return ws, f, root, sha256(root / "versions" / f["id"] / "v0001.xlsx")


@pytest.mark.parametrize("point", FAULT_POINTS)
def test_g_fault_at_each_point_leaves_previous_version(
    client: TestClient, settings: Settings, tmp_path: Path, point: str
) -> None:
    _ws, f, root, v1_sha = _prepare(client, settings, tmp_path)
    saves = client.app.state.container.saves  # type: ignore[attr-defined]
    saves._fault = _fault_at(point)
    job = save(client, f["id"])
    assert job["status"] == "failed"
    assert client.get(f"{API}/saves/{job['saveId']}").json()["state"] == "aborted"
    _assert_untouched(client, root, f, v1_sha)
    vault = root / "vault" / "originals" / f"{f['sha256']}.xlsx"
    # the same pending operations save fine afterwards; previous version deleted, original intact
    saves._fault = lambda _p: None
    ok = save(client, f["id"])
    assert ok["status"] == "succeeded", ok
    after = client.get(f"{API}/files/{f['id']}").json()
    assert after["pendingChanges"] == 0 and after["currentVersion"]["versionNo"] == 2
    assert _files_on_disk(root, "versions") == [f"versions/{f['id']}/v0002.xlsx"]
    assert sha256(vault) == f["sha256"]
    assert [s for _i, s in _journal(root)] == ["aborted", "committed"]


def test_g_verification_failure_aborts(
    client: TestClient, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ws, f, root, v1_sha = _prepare(client, settings, tmp_path)

    def broken(*_a: object, **_k: object) -> dict[str, Any]:
        raise VerificationFailedError("simulated mismatch", {"check": "row_fingerprints"})

    monkeypatch.setattr(engine, "verify_ooxml", broken)
    job = save(client, f["id"])
    assert job["status"] == "failed" and job["error"]["code"] == "SAVE_VERIFICATION_FAILED"
    status = client.get(f"{API}/saves/{job['saveId']}").json()
    assert status["state"] == "aborted" and status["error"]["code"] == "SAVE_VERIFICATION_FAILED"
    _assert_untouched(client, root, f, v1_sha)


def _run_child(data_dir: Path, mode: str, state: Path, env_extra: dict[str, str]) -> int:
    env = {**os.environ, **env_extra, "PYTHONPATH": str(BACKEND)}
    proc = subprocess.run(
        [sys.executable, "-m", "tests.integrity.crash_child", str(data_dir), mode, str(state)],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 137, proc.stderr.decode()[-3000:]
    return proc.returncode


def _fresh_client(data_dir: Path) -> tuple[TestClient, SessionAuthority]:
    auth = SessionAuthority()
    settings = Settings(mode="test", data_dir=data_dir, web_dist_dir=None)
    client = TestClient(create_app(settings, auth=auth), base_url="http://127.0.0.1:8765")
    return client, auth


def _login(client: TestClient, auth: SessionAuthority) -> None:
    client.get("/auth/bootstrap", params={"otp": auth.issue_otp()}, follow_redirects=False)
    client.headers[CSRF_HEADER] = client.cookies[CSRF_COOKIE]
    client.headers["Origin"] = "http://127.0.0.1:8765"


@pytest.mark.slow
@pytest.mark.parametrize("point", FAULT_POINTS)
def test_g_q_process_killed_during_save_recovers(tmp_path: Path, point: str) -> None:
    data_dir = tmp_path / "data"
    state_file = tmp_path / "state.json"
    _run_child(data_dir, "save", state_file, {FAULT_ENV: point})
    state = json.loads(state_file.read_text())
    root = ws_root(data_dir, state["ws"])
    v1 = root / "versions" / state["file"] / "v0001.xlsx"
    v1_sha = sha256(v1)
    expected = "writing" if point in ("after_write", "after_verify") else "verified"
    assert [s for _i, s in _journal(root)] == [expected]
    client, auth = _fresh_client(data_dir)
    with client:
        _login(client, auth)
        opened = client.post(f"{API}/workspaces/{state['ws']}/open").json()
        save_id = _journal(root)[0][0]
        assert opened["recovery"]["abortedSaves"] == [save_id]
        assert _journal(root) == [(save_id, "aborted")]
        f = client.get(f"{API}/files/{state['file']}").json()
        assert f["currentVersion"]["versionNo"] == 1 and sha256(v1) == v1_sha
        _assert_untouched(client, root, f, v1_sha)
        ok = save(client, f["id"])  # resumable: the same pending edits save after recovery
        assert ok["status"] == "succeeded"
        assert (
            client.get(f"{API}/worksheets/{worksheets(client, f['id'])[0]['id']}/cells/B2").json()["current"][
                "raw"
            ]
            == "قبل الانقطاع"
        )


@pytest.mark.slow
def test_q_process_killed_during_import_recovers(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    state_file = tmp_path / "state.json"
    _run_child(data_dir, "import", state_file, {})
    state = json.loads(state_file.read_text())
    root = ws_root(data_dir, state["ws"])
    with sqlite3.connect(root / "workspace.db") as con:
        assert con.execute("SELECT status FROM source_files").fetchone() == ("analyzing",)
        assert con.execute("SELECT count(*) FROM records").fetchone()[0] == 5000  # first batch only
    client, auth = _fresh_client(data_dir)
    with client:
        _login(client, auth)
        opened = client.post(f"{API}/workspaces/{state['ws']}/open").json()
        assert len(opened["recovery"]["interruptedImports"]) == 1
        assert len(opened["recovery"]["interruptedJobs"]) == 1
        files = client.get(f"{API}/workspaces/{state['ws']}/files").json()["items"]
        assert files[0]["status"] == "failed" and files[0]["error"]["code"] == "IMPORT_INTERRUPTED"
        with sqlite3.connect(root / "workspace.db") as con:
            assert con.execute("SELECT count(*) FROM records").fetchone()[0] == 0  # partial rows removed
        assert _files_on_disk(root, "staging") == [] and _files_on_disk(root, "versions") == []
        # resumable: uploading the same file again re-runs the analysis
        again = import_file(client, state["ws"], tmp_path / "big.xlsx")
        assert (
            again["status"] == "analyzed" and again["recordCount"] == 12_001 + 2
        )  # + the 2 rows of the second sheet
