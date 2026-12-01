"""DTOs for /api/v1/system/*."""

from typing import Literal

from app.api.schemas.base import ApiModel


class HealthResponse(ApiModel):
    status: Literal["ready", "starting"]
    version: str


class SqliteInfo(ApiModel):
    version: str
    fts5: bool
    json_functions: bool


class SystemInfoResponse(ApiModel):
    app_version: str
    api_version: str
    mode: Literal["web", "desktop", "test"]
    bind_host: str
    python_version: str
    platform: str
    sqlite: SqliteInfo
    data_dir: str
