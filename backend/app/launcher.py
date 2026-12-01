"""DataGuardExcel launcher — entry point of ``DataGuardExcel.exe`` and of ``python -m app`` (ADR-035).

1. Single instance: an OS lock on ``data/run/instance.lock``. If another instance holds it, ask that
   instance for a fresh one-time code (``instance.json`` holds its port and a local secret), open
   the browser on it and exit.
2. Bind a free port on 127.0.0.1 (the socket is handed to Uvicorn, so there is no bind race).
3. Generate the per-run secrets and a one-time bootstrap code (OTP).
4. Start Uvicorn in this process, wait for ``/api/v1/system/health``, then open the default browser
   on ``http://127.0.0.1:<port>/auth/bootstrap?otp=…``.
5. Stop on Ctrl+C / console close / ``POST /api/v1/system/shutdown``; remove ``instance.json``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

import structlog
import uvicorn

from app.core.config import LOOPBACK_HOST, Settings, get_settings
from app.core.logging import configure_logging
from app.main import create_app
from app.security.tokens import LAUNCHER_HEADER, SessionAuthority

log = structlog.get_logger("dataguard.launcher")

LOCK_FILE = "instance.lock"
INFO_FILE = "instance.json"
HEALTH_PATH = "/api/v1/system/health"


# --------------------------------------------------------------------------- single instance
class InstanceLock:
    """Exclusive, process-lifetime OS lock (released automatically if the process dies)."""

    def __init__(self, run_dir: Path) -> None:
        run_dir.mkdir(parents=True, exist_ok=True)
        self.path = run_dir / LOCK_FILE
        self._fh: IO[bytes] | None = None

    def acquire(self) -> bool:
        fh = self.path.open("a+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                self._fh.seek(0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None


@dataclass(frozen=True, slots=True)
class InstanceInfo:
    pid: int
    port: int
    secret: str

    @classmethod
    def read(cls, run_dir: Path) -> InstanceInfo | None:
        try:
            data = json.loads((run_dir / INFO_FILE).read_text(encoding="utf-8"))
            return cls(pid=int(data["pid"]), port=int(data["port"]), secret=str(data["secret"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def write(self, run_dir: Path) -> None:
        target = run_dir / INFO_FILE
        tmp = run_dir / f".{INFO_FILE}.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"pid": self.pid, "port": self.port, "secret": self.secret}, fh)
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(target)

    @staticmethod
    def remove(run_dir: Path) -> None:
        with contextlib.suppress(FileNotFoundError):
            (run_dir / INFO_FILE).unlink()


# --------------------------------------------------------------------------- helpers
def bind_loopback(port: int = 0) -> socket.socket:
    """Bind 127.0.0.1 only (ADR-017). ``port=0`` lets the OS pick a free port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        # Windows: SO_REUSEADDR would allow port hijacking; exclusive use is the safe option.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        # POSIX: allow rebinding a port still in TIME_WAIT after a restart (does not allow two
        # listeners on the same port).
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((LOOPBACK_HOST, port))
    sock.listen(128)
    sock.set_inheritable(False)
    return sock


def _local_request(
    port: int, path: str, *, method: str = "GET", headers: dict[str, str] | None = None, timeout: float = 2.0
) -> Any:
    # Plain loopback request; no proxies (a system proxy must never see the OTP).
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"http://{LOOPBACK_HOST}:{port}{path}",
        method=method,
        headers=headers or {},
        data=b"" if method == "POST" else None,
    )
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def wait_for_health(port: int, timeout_s: float = 30.0, is_alive: Callable[[], bool] = lambda: True) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline and is_alive():
        with contextlib.suppress(OSError, ValueError):
            if _local_request(port, HEALTH_PATH, timeout=1.0).get("status") == "ready":
                return True
        time.sleep(0.1)
    return False


def bootstrap_url(base: str, otp: str) -> str:
    return f"{base.rstrip('/')}/auth/bootstrap?otp={otp}"


def request_otp_from_running(info: InstanceInfo) -> str | None:
    try:
        data = _local_request(
            info.port, "/api/v1/auth/launcher-otp", method="POST", headers={LAUNCHER_HEADER: info.secret}
        )
    except (OSError, ValueError):
        return None
    otp = data.get("otp")
    return otp if isinstance(otp, str) else None


def _announce(url: str, *, opened: bool) -> None:
    lines = [
        "DataGuard Excel يعمل الآن — أغلق هذه النافذة لإيقافه.",
        "DataGuard Excel is running — close this window to stop it.",
        "رابط الدخول لمرة واحدة / one-time sign-in link:"
        if not opened
        else "تم فتح المتصفح / browser opened.",
    ]
    if not opened:
        lines.append(url)
    print("\n".join(lines), flush=True)


# --------------------------------------------------------------------------- main
@contextlib.contextmanager
def _instance(settings: Settings) -> Iterator[InstanceLock | None]:
    lock = InstanceLock(settings.run_dir)
    if not lock.acquire():
        yield None
        return
    try:
        yield lock
    finally:
        InstanceInfo.remove(settings.run_dir)
        lock.release()


def run(settings: Settings, *, open_browser: bool, fixed_port: bool) -> int:
    configure_logging(settings.log_dir, settings.log_level, console=False)
    with _instance(settings) as lock:
        if lock is None:
            return _hand_over_to_running(settings, open_browser=open_browser)
        try:
            sock = bind_loopback(settings.port if fixed_port else 0)
        except OSError as exc:
            log.error("launcher.bind_failed", port=settings.port, error_type=type(exc).__name__)
            print(
                f"تعذر استخدام المنفذ {settings.port} / port {settings.port} unavailable: {exc.strerror}",
                file=sys.stderr,
                flush=True,
            )
            return 2
        port = int(sock.getsockname()[1])
        settings = settings.model_copy(update={"port": port})
        auth = SessionAuthority()
        InstanceInfo(pid=os.getpid(), port=port, secret=auth.launcher_secret).write(settings.run_dir)

        server_ref: dict[str, uvicorn.Server] = {}

        def request_shutdown() -> None:
            server_ref["server"].should_exit = True

        app = create_app(settings, auth=auth, request_shutdown=request_shutdown)
        config = uvicorn.Config(
            app,
            host=LOOPBACK_HOST,
            port=port,
            log_config=None,
            access_log=False,  # the access log would contain the OTP query string
            server_header=False,
            proxy_headers=False,
            lifespan="on",
        )
        server = uvicorn.Server(config)
        server_ref["server"] = server
        base = settings.dev_origin or f"http://{LOOPBACK_HOST}:{port}"

        def after_ready() -> None:
            if not wait_for_health(port, is_alive=lambda: not server.should_exit):
                log.error("launcher.health_timeout", port=port)
                return
            url = bootstrap_url(base, auth.issue_otp())
            opened = open_browser and webbrowser.open(url)
            _announce(url, opened=bool(opened))
            log.info("launcher.ready", port=port, browser_opened=bool(opened))

        threading.Thread(target=after_ready, name="dg-launcher-ready", daemon=True).start()
        log.info("launcher.starting", port=port, data_dir=str(settings.data_dir))
        try:
            server.run(sockets=[sock])
        finally:
            sock.close()
            log.info("launcher.stopped")
    return 0


def _hand_over_to_running(settings: Settings, *, open_browser: bool) -> int:
    info = InstanceInfo.read(settings.run_dir)
    otp = request_otp_from_running(info) if info else None
    if info is None or otp is None:
        print(
            "DataGuard Excel يعمل بالفعل لكن تعذر الاتصال به. / Already running but not reachable.",
            file=sys.stderr,
            flush=True,
        )
        return 1
    url = bootstrap_url(settings.dev_origin or f"http://{LOOPBACK_HOST}:{info.port}", otp)
    opened = open_browser and webbrowser.open(url)
    print("DataGuard Excel يعمل بالفعل — تم فتح المتصفح عليه. / Already running.", flush=True)
    if not opened:
        print(url, flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="DataGuardExcel", description="DataGuard Excel (local, offline)")
    parser.add_argument(
        "--no-browser", action="store_true", help="print the sign-in link instead of opening it"
    )
    parser.add_argument("--port", type=int, default=None, help="fixed port (default: a free port)")
    args = parser.parse_args(argv)
    settings = get_settings()
    fixed = args.port is not None or "DG_PORT" in os.environ
    if args.port is not None:
        settings = settings.model_copy(update={"port": args.port})
    return run(settings, open_browser=not args.no_browser, fixed_port=fixed)


if __name__ == "__main__":
    raise SystemExit(main())
