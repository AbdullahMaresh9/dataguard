"""Child process for TEST G-prime / Q: drives the real app and dies mid-way (os._exit), as a power cut would.

usage: python -m tests.integrity.crash_child <data_dir> <save|import|export> <state.json>
The save variant relies on DATAGUARD_TEST_CRASH_AT=<fault point> (honoured in test mode only).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.infrastructure.database.file_store import SqliteFileRepository
from app.main import create_app
from app.security.tokens import CSRF_COOKIE, CSRF_HEADER, SessionAuthority
from tests.fixtures import factory
from tests.support import API, create_ws, edit, import_file, upload, wait_job, worksheets


def main() -> None:
    data_dir, mode, state_path = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    settings = Settings(mode="test", data_dir=data_dir, web_dist_dir=None)
    auth = SessionAuthority()
    with TestClient(create_app(settings, auth=auth), base_url="http://127.0.0.1:8765") as client:
        client.get("/auth/bootstrap", params={"otp": auth.issue_otp()}, follow_redirects=False)
        client.headers[CSRF_HEADER] = client.cookies[CSRF_COOKIE]
        client.headers["Origin"] = "http://127.0.0.1:8765"
        ws = create_ws(client)
        state: dict[str, str] = {"ws": ws}
        if mode == "save":
            f = import_file(client, ws, factory.normal_students(data_dir.parent / "s.xlsx"))
            sheet = worksheets(client, f["id"])[0]
            edit(client, ws, sheet["id"], 2, 2, {"t": "s", "raw": "قبل الانقطاع"})
            edit(client, ws, sheet["id"], 3, 5, {"t": "n", "raw": "42"})
            state["file"] = f["id"]
            state_path.write_text(json.dumps(state))
            r = client.post(f"{API}/files/{f['id']}/save")
            wait_job(client, r.json()["jobId"])
        elif mode == "export":
            from app.infrastructure.filesystem.export_files import LocalExportFiles

            f = import_file(client, ws, factory.normal_students(data_dir.parent / "s.xlsx"))
            folder = data_dir.parent / "exports"
            assert client.put(f"{API}/settings/export-folder", json={"path": str(folder)}).status_code == 200

            def power_cut(fh: Any, chunk: bytes) -> None:
                fh.write(chunk[: len(chunk) // 2])
                fh.flush()
                os._exit(137)  # half of the file is in the temp file of the export folder

            LocalExportFiles._write_chunk = staticmethod(power_cut)  # type: ignore[method-assign,assignment]
            state["file"] = f["id"]
            state_path.write_text(json.dumps(state))
            r = client.post(
                f"{API}/exports",
                json={"fileId": f["id"], "format": "xlsx", "target": {"mode": "export_folder"}},
            )
            wait_job(client, r.json()["jobId"])
        else:
            calls = {"n": 0}
            real = SqliteFileRepository.add_records

            def dying(self: SqliteFileRepository, *args: object, **kwargs: object) -> None:
                calls["n"] += 1
                if calls["n"] == 2:
                    os._exit(137)  # after the first committed batch
                real(self, *args, **kwargs)  # type: ignore[arg-type]

            SqliteFileRepository.add_records = dying  # type: ignore[method-assign]
            state_path.write_text(json.dumps(state))
            r = upload(client, ws, factory.normal_students(data_dir.parent / "big.xlsx", rows=12_000))
            wait_job(client, r.json()["jobId"])
    sys.exit(3)  # should never get here: the crash point must have fired


if __name__ == "__main__":
    main()
