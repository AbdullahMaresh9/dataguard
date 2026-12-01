"""FastAPI application factory (composition root for the HTTP layer)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.telemetry import TelemetryConfig

from app.api.routes import system
from app.core.config import API_VERSION, APP_VERSION, Settings, get_settings

NO_TELEMETRY: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="DataGuard Excel API",
        version=APP_VERSION,
        openapi_url=f"/api/{API_VERSION}/openapi.json",
        docs_url=None,  # Swagger UI loads assets from a CDN by default -> disabled (NFR-01)
        redoc_url=None,
        # FastAPI >=0.16x ships native OpenTelemetry hooks that can auto-add OTLP exporters from
        # environment variables. The product must never emit telemetry (NFR-01, ADR-017): every
        # signal is switched off explicitly so no env var can re-enable it.
        telemetry=NO_TELEMETRY,
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.include_router(system.router, prefix=f"/api/{API_VERSION}")

    # Web mode: serve the locally built SPA from the same origin (ARCHITECTURE.md §3.1).
    dist = settings.web_dist_dir
    if settings.mode == "web" and dist is not None and (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app
