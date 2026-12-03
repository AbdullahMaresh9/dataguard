"""Launcher (ADR-035): loopback-only bind, single instance, OTP sign-in, shutdown, clean logs."""

import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from app.launcher import InstanceInfo, InstanceLock, bind_loopback

BACKEND = Path(__file__).resolve().parents[2]


def test_bind_loopback_only() -> None:
    sock = bind_loopback(0)
    try:
        host, port = sock.getsockname()
        assert host == "127.0.0.1" and port > 0
    finally:
        sock.close()


def test_instance_lock_is_exclusive(tmp_path: Path) -> None:
    a, b = InstanceLock(tmp_path), InstanceLock(tmp_path)
    assert a.acquire()
    assert not b.acquire()
    a.release()
    assert b.acquire()
    b.release()


def test_instance_info_roundtrip(tmp_path: Path) -> None:
    info = InstanceInfo(pid=1, port=5000, secret=secrets.token_urlsafe(8))
    info.write(tmp_path)
    assert InstanceInfo.read(tmp_path) == info
    if os.name == "posix":
        assert (tmp_path / "instance.json").stat().st_mode & 0o077 == 0
    InstanceInfo.remove(tmp_path)
    assert InstanceInfo.read(tmp_path) is None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a: object, **_k: object) -> None:
        return None


def _socket_inodes(pid: int) -> set[str]:
    inodes: set[str] = set()
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            target = str(fd.readlink())
        except OSError:
            continue
        if target.startswith("socket:["):
            inodes.add(target[8:-1])
    return inodes


def _listening_on(port: int, pid: int) -> set[str]:
    """Local addresses of the LISTEN sockets on ``port`` owned by ``pid`` (Linux /proc).

    Filtering by the process's socket inodes matters: another process in the machine may listen
    on the same port number on a different address (seen in CI on a link-local interface).
    """
    owned = _socket_inodes(pid)
    found: set[str] = set()
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        with Path(name).open(encoding="ascii") as fh:
            for line in fh.readlines()[1:]:
                fields = line.split()
                local, state, inode = fields[1], fields[3], fields[9]
                addr, p = local.split(":")
                if int(p, 16) == port and state == "0A" and inode in owned:
                    found.add(addr)
    return found


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="uses /proc/net to inspect sockets")
def test_end_to_end_launch(tmp_path: Path) -> None:
    env = {**os.environ, "DG_DATA_DIR": str(tmp_path / "data"), "DG_WEB_DIST_DIR": ""}
    env.pop("DG_PORT", None)
    cmd = [sys.executable, "-m", "app", "--no-browser"]
    proc = subprocess.Popen(
        cmd, cwd=BACKEND, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        url = ""
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and proc.stdout is not None:
            line = proc.stdout.readline()
            if "/auth/bootstrap?otp=" in line:
                url = line.strip()
                break
        assert url, proc.stderr.read() if proc.stderr else ""
        port = int(url.split(":")[2].split("/")[0])
        assert _listening_on(port, proc.pid) == {"0100007F"}  # 127.0.0.1 only, no IPv6/any

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        with pytest.raises(urllib.error.HTTPError) as redirect:
            opener.open(url, timeout=5)
        assert redirect.value.code == 303
        cookies = dict(c.split(";")[0].split("=", 1) for c in redirect.value.headers.get_all("Set-Cookie"))
        with pytest.raises(urllib.error.HTTPError) as reused:
            opener.open(url, timeout=5)
        assert reused.value.code == 401  # OTP single use

        # Second launch hands over to the running instance with a fresh OTP.
        second = subprocess.run(cmd, cwd=BACKEND, env=env, capture_output=True, text=True, timeout=30)
        assert second.returncode == 0 and "/auth/bootstrap?otp=" in second.stdout
        assert second.stdout.strip().splitlines()[-1] != url

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1/system/shutdown",
            method="POST",
            data=b"",
            headers={
                "Cookie": f"dg_session={cookies['dg_session']}; dg_csrf={cookies['dg_csrf']}",
                "X-DataGuard-CSRF": cookies["dg_csrf"],
                "Origin": f"http://127.0.0.1:{port}",
            },
        )
        assert opener.open(req, timeout=5).status == 202
        assert proc.wait(timeout=20) == 0
        assert not (tmp_path / "data" / "run" / "instance.json").exists()

        log_text = (tmp_path / "data" / "logs" / "app.jsonl").read_text(encoding="utf-8")
        otp = url.split("otp=")[1]
        assert otp not in log_text and cookies["dg_session"] not in log_text
        events = {json.loads(line)["event"] for line in log_text.splitlines()}
        assert {"launcher.starting", "launcher.ready", "http.request", "launcher.stopped"} <= events
        with socket.socket() as s:
            assert s.connect_ex(("127.0.0.1", port)) != 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM semantics (Windows: console handler, unit-tested)")
def test_sigterm_stops_gracefully_and_cleans_up(tmp_path: Path) -> None:
    """Closing / terminating must remove instance.json (Uvicorn would re-raise SIGTERM first)."""
    env = {**os.environ, "DG_DATA_DIR": str(tmp_path / "data"), "DG_WEB_DIST_DIR": ""}
    env.pop("DG_PORT", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "app", "--no-browser"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and proc.stdout is not None:
            if "/auth/bootstrap?otp=" in proc.stdout.readline():
                break
        info = tmp_path / "data" / "run" / "instance.json"
        assert info.exists()
        proc.terminate()
        assert proc.wait(timeout=20) == 0
        assert not info.exists()
        log_text = (tmp_path / "data" / "logs" / "app.jsonl").read_text(encoding="utf-8")
        assert "launcher.stopped" in log_text
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_fixed_port_in_use_reports_error(tmp_path: Path) -> None:
    holder = bind_loopback(0)
    try:
        port = holder.getsockname()[1]
        env = {**os.environ, "DG_DATA_DIR": str(tmp_path / "data")}
        result = subprocess.run(
            [sys.executable, "-m", "app", "--no-browser", "--port", str(port)],
            cwd=BACKEND,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 2 and str(port) in result.stderr
        assert "Traceback" not in result.stderr
        assert not (tmp_path / "data" / "run" / "instance.json").exists()
    finally:
        holder.close()
