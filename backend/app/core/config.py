"""Application configuration (environment variables prefixed with ``DG_``).

Security invariant (ADR-017): the backend binds to the IPv4 loopback address only.
The host is *not* configurable; any attempt to set ``DG_HOST`` to another value is
rejected at startup instead of being silently ignored.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOST: Literal["127.0.0.1"] = "127.0.0.1"
APP_VERSION = "0.1.0"
API_VERSION = "v1"

_REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Runtime settings. Values come from ``DG_*`` environment variables."""

    model_config = SettingsConfigDict(env_prefix="DG_", extra="ignore", frozen=True)

    mode: Literal["web", "desktop", "test"] = "web"
    host: Literal["127.0.0.1"] = LOOPBACK_HOST
    port: int = Field(default=8765, ge=1024, le=65535)
    data_dir: Path = _REPO_ROOT / "data"
    web_dist_dir: Path | None = _REPO_ROOT / "apps" / "web" / "dist"
    log_level: Literal["debug", "info", "warning", "error"] = "info"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
