"""System endpoints: health and runtime information (API_CONTRACTS.md §4)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from app.api.schemas.system import HealthResponse, SqliteInfo, SystemInfoResponse
from app.core.config import API_VERSION, APP_VERSION, Settings, get_settings
from app.core.runtime_info import platform_name, probe_sqlite, python_version
from app.domain.errors import SaveInProgressError

router = APIRouter(prefix="/system", tags=["system"])

SettingsDep = Annotated[Settings, Depends(get_settings)]


@router.get("/health", response_model=HealthResponse, operation_id="getHealth")
def get_health() -> HealthResponse:
    """Readiness probe used by the launcher (DataGuardExcel.exe, ADR-035). Exposes no user data."""
    return HealthResponse(status="ready", version=APP_VERSION)


@router.get("/info", response_model=SystemInfoResponse, operation_id="getSystemInfo")
def get_system_info(settings: SettingsDep) -> SystemInfoResponse:
    sqlite = probe_sqlite()
    return SystemInfoResponse(
        app_version=APP_VERSION,
        api_version=API_VERSION,
        mode=settings.mode,
        bind_host=settings.host,
        python_version=python_version(),
        platform=platform_name(),
        sqlite=SqliteInfo(version=sqlite.version, fts5=sqlite.fts5, json_functions=sqlite.json),
        data_dir=str(settings.data_dir),
    )


@router.post(
    "/shutdown",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="shutdownServer",
    responses={409: {"description": "A save is in progress"}},
)
def shutdown(request: Request) -> None:
    """Orderly stop requested from the UI (ADR-035). Refused while a save runs (409
    SAVE_IN_PROGRESS); running jobs are asked to cancel and the lifespan handler closes the databases."""
    container = getattr(request.app.state, "container", None)
    if container is not None and container.saves.active_count() > 0:
        raise SaveInProgressError("a save is in progress")
    callback = getattr(request.app.state, "request_shutdown", None)
    if callable(callback):
        callback()
