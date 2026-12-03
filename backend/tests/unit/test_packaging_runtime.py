"""Phase 9 (Windows packaging): frozen-path resolution, console handling and the PyInstaller spec."""

from __future__ import annotations

import io
import sys
import threading
from pathlib import Path

import pytest

from app.core import config
from app.launcher import (
    CTRL_BREAK_EVENT,
    CTRL_C_EVENT,
    CTRL_CLOSE_EVENT,
    CTRL_SHUTDOWN_EVENT,
    console_event_handler,
    ensure_utf8_streams,
)

REPO = Path(__file__).resolve().parents[3]
SPEC = REPO / "packaging" / "DataGuardExcel.spec"


# ------------------------------------------------------------------ frozen paths (ADR-035)
def test_frozen_data_dir_is_under_localappdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    local = tmp_path / "بيانات محلية"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    assert config.default_data_dir() == local / "DataGuardExcel" / "data"


def test_frozen_web_dir_is_inside_the_bundle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bundle = tmp_path / "مجلد البرنامج" / "DataGuardExcel" / "_internal"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    assert config.default_web_dist_dir() == bundle / "web"


def test_development_paths_are_in_the_checkout() -> None:
    assert not config.is_frozen()
    assert config.default_data_dir() == REPO / "data"
    assert config.default_web_dist_dir() == REPO / "apps" / "web" / "dist"


# ------------------------------------------------------------------ console
def test_ctrl_c_is_left_to_python() -> None:
    calls: list[str] = []
    handle = console_event_handler(lambda: calls.append("stop"), threading.Event())
    assert handle(CTRL_C_EVENT) is False
    assert calls == []


def test_ctrl_break_requests_shutdown_without_waiting() -> None:
    calls: list[str] = []
    handle = console_event_handler(lambda: calls.append("stop"), threading.Event(), grace_s=30)
    assert handle(CTRL_BREAK_EVENT) is True
    assert calls == ["stop"]


@pytest.mark.parametrize("event", [CTRL_CLOSE_EVENT, CTRL_SHUTDOWN_EVENT])
def test_closing_the_window_waits_for_the_server_to_stop(event: int) -> None:
    stopped = threading.Event()
    order: list[str] = []

    def request_shutdown() -> None:
        order.append("stop requested")
        threading.Timer(0.05, lambda: (order.append("server stopped"), stopped.set())).start()

    handle = console_event_handler(request_shutdown, stopped, grace_s=5)
    assert handle(event) is True
    order.append("handler returned")
    assert order == ["stop requested", "server stopped", "handler returned"]


def test_closing_the_window_wait_is_bounded() -> None:
    handle = console_event_handler(lambda: None, threading.Event(), grace_s=0.05)
    assert handle(CTRL_CLOSE_EVENT) is True


def test_redirected_ansi_stream_is_reopened_as_utf8(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = io.BytesIO()
    ansi = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", ansi)
    monkeypatch.setattr(sys, "stderr", None)
    ensure_utf8_streams()
    print("DataGuard Excel يعمل الآن", flush=True)
    assert raw.getvalue().decode("utf-8").strip() == "DataGuard Excel يعمل الآن"


# ------------------------------------------------------------------ spec / build inputs
def test_spec_bundles_web_migrations_and_console_exe() -> None:
    text = SPEC.read_text(encoding="utf-8")
    for needle in ('"web"', "migrations", "console=True", "upx=False", 'contents_directory="_internal"'):
        assert needle in text, needle
    assert (REPO / "packaging" / "entry.py").is_file()
    assert (REPO / "packaging" / "assets" / "DataGuardExcel.ico").is_file()


def test_icon_is_a_valid_multi_size_ico() -> None:
    data = (REPO / "packaging" / "assets" / "DataGuardExcel.ico").read_bytes()
    reserved, kind, count = int.from_bytes(data[0:2], "little"), data[2], data[4]
    assert (reserved, kind) == (0, 1)
    sizes = {data[6 + 16 * i] or 256 for i in range(count)}
    assert {16, 32, 48, 256} <= sizes


def test_alembic_migrations_ship_as_sources() -> None:
    """Alembic discovers revisions by listing ``versions/*.py`` at run time, so the bundle must keep
    the sources (the spec adds them as data files)."""
    base = REPO / "backend" / "app" / "infrastructure" / "database" / "migrations"
    for kind in ("catalog", "workspace"):
        assert (base / kind / "env.py").is_file()
        assert list((base / kind / "versions").glob("*.py"))
