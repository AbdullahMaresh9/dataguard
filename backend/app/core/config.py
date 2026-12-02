"""Application configuration (environment variables prefixed with ``DG_``).

Security invariant (ADR-017): the backend binds to the IPv4 loopback address only.
The host is *not* configurable; any attempt to set ``DG_HOST`` to another value is
rejected at startup instead of being silently ignored.
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOST: Literal["127.0.0.1"] = "127.0.0.1"
APP_VERSION = "0.1.0"
API_VERSION = "v1"

_REPO_ROOT = Path(__file__).resolve().parents[3]
APP_DIR_NAME = "DataGuardExcel"


def is_frozen() -> bool:
    """True inside the PyInstaller bundle (DataGuardExcel.exe, ADR-035)."""
    return bool(getattr(sys, "frozen", False))


def default_data_dir() -> Path:
    """Packaged: ``%LOCALAPPDATA%\\DataGuardExcel\\data`` (never inside the program folder, ADR-035).
    Development checkout: ``<repo>/data``. ``DG_DATA_DIR`` overrides both."""
    if is_frozen():
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / ".local" / "share"
        return root / APP_DIR_NAME / "data"
    return _REPO_ROOT / "data"


def default_export_dir() -> Path:
    """Default export folder until the user sets one: ``Documents\\DataGuardExcel Exports``."""
    return Path.home() / "Documents" / "DataGuardExcel Exports"


def default_web_dist_dir() -> Path:
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "web"
    return _REPO_ROOT / "apps" / "web" / "dist"


class Settings(BaseSettings):
    """Runtime settings. Values come from ``DG_*`` environment variables."""

    model_config = SettingsConfigDict(env_prefix="DG_", extra="ignore", frozen=True)

    mode: Literal["web", "test"] = "web"
    host: Literal["127.0.0.1"] = LOOPBACK_HOST
    port: int = Field(default=8765, ge=1024, le=65535)
    data_dir: Path = Field(default_factory=default_data_dir)
    # Default export folder (FR-12.03) until one is set in the settings page.
    export_dir: Path = Field(default_factory=default_export_dir)
    web_dist_dir: Path | None = Field(default_factory=default_web_dist_dir)
    log_level: Literal["debug", "info", "warning", "error"] = "info"
    # Development only: the Vite dev server origin (e.g. http://localhost:5173) that proxies /api
    # and /auth to the backend. Added to the Origin allowlist; never set in the packaged build.
    dev_origin: str | None = None
    max_upload_mb: int = Field(default=200, ge=1, le=4096)
    job_workers: int = Field(default=2, ge=1, le=8)

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def run_dir(self) -> Path:
        return self.data_dir / "run"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
