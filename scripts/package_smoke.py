"""Smoke test of the ready-to-run folder (Phase 9 exit criteria, ROADMAP §Phase 9).

    python scripts/package_smoke.py --package <DataGuardExcel folder | zip> --fixtures <dir> \
        --work <scratch dir> [--report report.json]

Standard library only (+ ``psutil`` when available, for the socket checks). Runs on Windows and
Linux. Steps — every one is reported PASS/FAIL and the exit code is 1 if any failed:

 1. copy/extract the package into ``<work>/مجلد اختبار DataGuard/`` (Arabic + spaces in the path);
    the data folder comes from ``LOCALAPPDATA`` (set to ``<work>/بيانات محلية``) — the packaged
    default, no ``DG_DATA_DIR``;
 2. launch ``DataGuardExcel(.exe) --no-browser``; time until the sign-in link and until healthy;
 3. sign in with the one-time link (cookie + CSRF), the SPA is served from the bundle;
 4. import (an Arabic file name) → edit a cell → save → export (download) → the exported file
    contains the edit; the data lives under LOCALAPPDATA, nothing is written next to the exe;
 5. only 127.0.0.1 sockets (listening and connected);
 6. a second launch hands over to the running instance (same port, new working sign-in link) and
    exits; still one server;
 7. stop like closing the window (Windows: Ctrl+Break → console handler; POSIX: SIGTERM) → the
    server ends, the port closes, ``instance.json`` is removed;
 8. start again (data kept), stop with the in-app "stop server" endpoint.

Offline (test J) is enforced by the caller: ``scripts/windows/smoke_package.ps1`` blocks the exe
in Windows Firewall; on Linux run this inside ``unshare -rn`` (only loopback exists).
"""

from __future__ import annotations

import argparse
import http.cookiejar
import io
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path
from typing import Any

try:
    import psutil
except ImportError:  # pragma: no cover - optional
    psutil = None

WINDOWS = sys.platform == "win32"
EXE_NAME = "DataGuardExcel.exe" if WINDOWS else "DataGuardExcel"
URL_RE = re.compile(r"http://127\.0\.0\.1:(\d+)/auth/bootstrap\?otp=[A-Za-z0-9_\-]+")
API = "/api/v1"
TERMINAL = {"succeeded", "failed", "cancelled", "interrupted"}
EDIT_VALUE = "Smoke-Test-0919"
UPLOAD_NAME = "نموذج تسجيل وحصر البيانات (اختبار).xlsx"


class Check:
    def __init__(self) -> None:
        self.results: list[dict[str, Any]] = []

    def __call__(self, name: str, ok: bool, detail: Any = "") -> bool:
        self.results.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)
        return bool(ok)

    @property
    def failed(self) -> list[str]:
        return [r["check"] for r in self.results if not r["ok"]]


# ------------------------------------------------------------------ process
class Running:
    def __init__(self, exe: Path, env: dict[str, str]) -> None:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0
        self.started = time.monotonic()
        self.proc = subprocess.Popen(  # noqa: S603 - the package under test
            [str(exe), "--no-browser"],
            cwd=str(exe.parent.parent),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        self.lines: queue.Queue[str] = queue.Queue()
        self.output: list[str] = []
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip()
            self.output.append(line)
            self.lines.put(line)

    def wait_url(self, timeout: float) -> tuple[str | None, float]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = self.lines.get(timeout=0.2)
            except queue.Empty:
                if self.proc.poll() is not None and self.lines.empty():
                    break
                continue
            m = URL_RE.search(line)
            if m:
                return m.group(0), time.monotonic() - self.started
        return None, time.monotonic() - self.started

    def stop_like_close(self) -> None:
        if WINDOWS:
            os.kill(self.proc.pid, signal.CTRL_BREAK_EVENT)
        else:
            self.proc.send_signal(signal.SIGTERM)

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)


# ------------------------------------------------------------------ HTTP
class Client:
    def __init__(self, port: int) -> None:
        self.base = f"http://127.0.0.1:{port}"
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self.jar),
        )

    def csrf(self) -> str:
        return next((c.value or "" for c in self.jar if c.name == "dg_csrf"), "")

    def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 30,
    ) -> tuple[int, dict[str, str], bytes]:
        url = path if path.startswith("http") else f"{self.base}{path}"
        h = {"Origin": self.base, "X-DataGuard-CSRF": self.csrf(), **(headers or {})}
        req = urllib.request.Request(url, data=body, method=method, headers=h)  # noqa: S310 - loopback http
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def json(self, method: str, path: str, payload: Any = None, **kw: Any) -> tuple[int, Any, dict[str, str]]:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json", **kw.pop("headers", {})}
        status, hdrs, raw = self.request(method, path, body, headers, **kw)
        data = json.loads(raw) if raw and hdrs.get("content-type", "").startswith("application") else raw
        return status, data, hdrs

    def upload(self, ws_id: str, path: Path, name: str) -> tuple[int, Any]:
        boundary = uuid.uuid4().hex
        # Browsers send the UTF-8 file name as-is in the quoted filename parameter.
        head = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        )
        body = head.encode("utf-8") + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        status, _h, raw = self.request(
            "POST",
            f"{API}/workspaces/{ws_id}/files",
            body,
            {"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        return status, json.loads(raw)

    def wait_job(self, job_id: str, timeout: float = 120) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            _s, job, _h = self.json("GET", f"{API}/jobs/{job_id}")
            if job["status"] in TERMINAL or time.monotonic() > deadline:
                return job
            time.sleep(0.1)


def healthy(port: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < deadline:
        try:
            with opener.open(f"http://127.0.0.1:{port}{API}/system/health", timeout=1) as r:
                if json.loads(r.read()).get("status") == "ready":
                    return True
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    return False


def port_open(port: int) -> bool:
    import socket

    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def sockets_loopback_only(pid: int) -> tuple[bool, list[str]]:
    if psutil is None:
        return True, ["psutil unavailable — skipped"]
    seen, bad = [], []
    for c in psutil.Process(pid).net_connections(kind="inet"):
        local = f"{c.laddr.ip}:{c.laddr.port}" if c.laddr else "-"
        remote = f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else ""
        seen.append(f"{c.status} {local} {remote}".strip())
        if (c.laddr and c.laddr.ip != "127.0.0.1") or (c.raddr and c.raddr.ip != "127.0.0.1"):
            bad.append(seen[-1])
    return not bad, bad or seen


def set_read_only(path: Path, read_only: bool) -> None:
    """POSIX: the program folder must work without write access (ADR-035); Windows: covered by
    "nothing written into the program folder"."""
    if WINDOWS:
        return
    for p in [path, *path.rglob("*")]:
        if p.is_symlink():
            continue
        mode = p.stat().st_mode
        p.chmod(mode & ~0o222 if read_only else mode | 0o200)


def folder_size(path: Path) -> tuple[int, int]:
    files = [p for p in path.rglob("*") if p.is_file() and not p.is_symlink()]
    return sum(p.stat().st_size for p in files), len(files)


# ------------------------------------------------------------------ flow
def sign_in(check: Check, url: str, port: int, label: str) -> Client:
    client = Client(port)
    status, _h, body = client.request("GET", url)
    check(
        f"{label}: one-time link signs in and serves the app",
        status == 200 and b"<div id=" in body,
        status,
    )
    check(f"{label}: CSRF cookie issued", bool(client.csrf()))
    return client


def import_edit_save_export(check: Check, client: Client, fixture: Path) -> str | None:
    status, ws, _h = client.json("POST", f"{API}/workspaces", {"name": "مساحة اختبار الحزمة"})
    if not check("create workspace", status == 201, status):
        return None
    ws_id = ws["id"]
    status, body = client.upload(ws_id, fixture, UPLOAD_NAME)
    job = client.wait_job(body["jobId"]) if status == 202 else {"status": status}
    if not check("import (Arabic file name)", job["status"] == "succeeded", job.get("status")):
        return ws_id
    file_id = body["files"][0]["id"]
    _s, file, _h = client.json("GET", f"{API}/files/{file_id}")
    check(
        "Arabic file name kept",
        file.get("originalFilename") == UPLOAD_NAME,
        file.get("originalFilename"),
    )
    _s, sheets, _h = client.json("GET", f"{API}/workbooks/{file_id}/worksheets")
    sheet = sheets[0]
    _s, page, _h = client.json("GET", f"{API}/worksheets/{sheet['id']}/rows?startRow=2&endRow=2")
    uid = page["rows"][0]["recordUid"]

    def cell_set(ack: list[str]) -> tuple[int, Any]:
        _s, _w, hdrs = client.json("GET", f"{API}/workspaces/{ws_id}")
        payload = {
            "workspaceId": ws_id,
            "type": "cell_set",
            "items": [{"recordUid": uid, "col": 2, "newValue": {"t": "s", "raw": EDIT_VALUE}}],
            "acknowledgedRisks": ack,
        }
        s, data, _ = client.json("POST", f"{API}/operations", payload, headers={"If-Match": hdrs["etag"]})
        return s, data

    status, data = cell_set([])
    if status == 409 and data.get("code") == "CONFIRMATION_REQUIRED":
        status, data = cell_set(sorted({r["code"] for r in data["params"]["risks"]}))
    check("edit a cell", status == 200, status)
    status, data, _h = client.json("POST", f"{API}/files/{file_id}/save")
    job = client.wait_job(data["jobId"]) if status == 202 else {"status": status}
    check("save a verified version", job["status"] == "succeeded", job.get("status"))
    _s, file, _h = client.json("GET", f"{API}/files/{file_id}")
    status, data, _h = client.json(
        "POST",
        f"{API}/exports",
        {"fileId": file_id, "format": file["format"], "target": {"mode": "download"}},
    )
    job = client.wait_job(data["jobId"]) if status == 202 else {"status": status}
    _s, export, _h = (
        client.json("GET", f"{API}/exports/{data.get('exportId')}") if status == 202 else (0, {}, {})
    )
    check(
        "export completes with verification",
        export.get("status") == "completed",
        export.get("status"),
    )
    status, _hdrs, blob = client.request("GET", f"{API}/exports/{data.get('exportId')}/download")
    contains = False
    if status == 200:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            contains = any(EDIT_VALUE.encode() in zf.read(n) for n in zf.namelist() if n.endswith(".xml"))
    check("exported file contains the edit", contains, f"{status} {len(blob)} bytes")
    return ws_id


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", required=True, type=Path, help="folder, .zip or .tar.gz")
    ap.add_argument("--fixtures", required=True, type=Path)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--zip", type=Path, help="distribution zip (size is reported)")
    ap.add_argument(
        "--place-only", action="store_true", help="only copy/extract the package and print the exe path"
    )
    ap.add_argument("--placed", action="store_true", help="reuse the package placed by --place-only")
    args = ap.parse_args()
    check = Check()
    report: dict[str, Any] = {"platform": sys.platform}

    # 1. place the package under a path with Arabic characters and spaces
    install = args.work / "مجلد اختبار DataGuard"
    if not args.placed:
        if (install / "DataGuardExcel").exists():
            set_read_only(install / "DataGuardExcel", False)
        shutil.rmtree(args.work, ignore_errors=True)
        install.mkdir(parents=True)
        if args.package.suffix.lower() == ".zip":
            with zipfile.ZipFile(args.package) as zf:
                zf.extractall(install)  # noqa: S202 - our own build artifact
        elif args.package.name.endswith(".tar.gz"):
            with tarfile.open(args.package) as tf:
                tf.extractall(install, filter="data")
        else:
            shutil.copytree(args.package, install / "DataGuardExcel", symlinks=True)
    pkg = install / "DataGuardExcel"
    exe = pkg / EXE_NAME
    if args.place_only:
        # The caller (smoke_package.ps1) blocks this exe in the firewall before the real run.
        # ASCII JSON (uXXXX escapes): safe whatever code page the calling console decodes with.
        print(json.dumps({"exe": str(exe)}), flush=True)
        return 0 if exe.is_file() else 1
    shutil.rmtree(args.work / "بيانات محلية", ignore_errors=True)
    check("package placed under a path with Arabic + spaces", exe.is_file(), str(exe))
    size, count = folder_size(pkg)
    report["package"] = {"bytes": size, "mb": round(size / 2**20, 1), "files": count}
    if args.zip and args.zip.is_file():
        report["package"]["zipMb"] = round(args.zip.stat().st_size / 2**20, 1)
    before = {p.relative_to(pkg) for p in pkg.rglob("*")}
    set_read_only(pkg, True)
    read_only = WINDOWS or not exe.parent.stat().st_mode & 0o222
    check("program folder set read-only for the run", read_only, "POSIX")
    local = args.work / "بيانات محلية"
    env = {k: v for k, v in os.environ.items() if not k.startswith("DG_")}
    env["LOCALAPPDATA"] = str(local)
    data_dir = local / "DataGuardExcel" / "data"

    # 2. first launch
    first = Running(exe, env)
    try:
        url, t_url = first.wait_url(90)
        if not check("first launch prints the sign-in link", url is not None, f"{t_url:.1f}s"):
            print("\n".join(first.output))
            return 1
        port = int(URL_RE.search(url).group(1))  # type: ignore[union-attr]
        t0 = time.monotonic()
        check("healthy", healthy(port, 30))
        report["startup"] = {
            "coldToLinkS": round(t_url, 2),
            "healthAfterLinkS": round(time.monotonic() - t0, 2),
        }
        check("bound to 127.0.0.1", url.startswith("http://127.0.0.1:"), url.split("?")[0])

        # 3-4. sign in, full flow
        client = sign_in(check, url, port, "first launch")
        import_edit_save_export(check, client, args.fixtures / "normal_students.xlsx")
        check(
            "data folder = LOCALAPPDATA\\DataGuardExcel\\data",
            (data_dir / "run" / "instance.json").is_file(),
        )
        after = {p.relative_to(pkg) for p in pkg.rglob("*")}
        check(
            "nothing written into the program folder",
            after == before,
            sorted(map(str, after - before))[:5],
        )
        _s, info, _h = client.json("GET", f"{API}/system/info")
        report["systemInfo"] = {k: info.get(k) for k in ("appVersion", "platform", "dataDir")}
        check(
            "server reports the LOCALAPPDATA data folder",
            Path(info.get("dataDir", "")) == data_dir,
        )

        # 5. sockets
        ok, detail = sockets_loopback_only(first.proc.pid)
        check("only loopback sockets", ok, detail)

        # 6. second launch → hand over
        second = Running(exe, env)
        url2, t2 = second.wait_url(60)
        code = second.proc.wait(30)
        check(
            "second launch exits (0) instead of starting a server",
            code == 0,
            f"code={code} {t2:.1f}s",
        )
        check(
            "second launch points at the running instance",
            url2 is not None and URL_RE.search(url2).group(1) == str(port),  # type: ignore[union-attr]
            (url2 or "").split("?")[0],
        )
        check(
            "second launch output says already running",
            any("Already running" in x for x in second.output),
        )
        if url2:
            sign_in(check, url2, port, "second launch link")
        check(
            "first instance still serving",
            first.proc.poll() is None and healthy(port, 5),
        )

        # 7. close the window (Ctrl+Break / SIGTERM)
        t0 = time.monotonic()
        first.stop_like_close()
        try:
            code = first.proc.wait(20)
        except subprocess.TimeoutExpired:
            code = None
        check(
            "closing stops the server",
            code is not None,
            f"code={code} {time.monotonic() - t0:.1f}s",
        )
        check("port closed", not port_open(port))
        check("instance.json removed", not (data_dir / "run" / "instance.json").exists())
    finally:
        first.kill()

    # 8. restart: data kept; stop from the app
    third = Running(exe, env)
    try:
        url3, t3 = third.wait_url(60)
        report["startup"]["warmToLinkS"] = round(t3, 2)
        if check("restart prints the sign-in link", url3 is not None, f"{t3:.1f}s"):
            port3 = int(URL_RE.search(url3).group(1))  # type: ignore[union-attr]
            client = sign_in(check, url3, port3, "restart")
            _s, wss, _h = client.json("GET", f"{API}/workspaces")
            items = wss.get("items", wss) if isinstance(wss, dict) else wss
            check(
                "workspace kept after restart",
                any(w["name"] == "مساحة اختبار الحزمة" for w in items),
            )
            status, _d, _h = client.json("POST", f"{API}/system/shutdown")
            try:
                code = third.proc.wait(20)
            except subprocess.TimeoutExpired:
                code = None
            check(
                "in-app stop ends the server",
                status == 202 and code is not None,
                f"{status} code={code}",
            )
    finally:
        third.kill()

    set_read_only(pkg, False)
    report["checks"] = check.results
    report["failed"] = check.failed
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("package", "startup")}, ensure_ascii=False))
    print(
        "SMOKE",
        "FAILED: " + ", ".join(check.failed) if check.failed else "PASSED",
        flush=True,
    )
    return 1 if check.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
