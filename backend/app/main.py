"""FastAPI application factory (composition root for the HTTP layer)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.telemetry import TelemetryConfig

from app.api.errors import install_error_handlers
from app.api.middleware.security import SecurityMiddleware
from app.api.routes import auth as auth_routes
from app.api.routes import (
    editing,
    exports,
    files,
    matching,
    quality,
    reconciliation,
    structure,
    system,
    workspaces,
)
from app.core.config import API_VERSION, APP_VERSION, Settings, get_settings
from app.core.container import build_container
from app.security.host_origin import OriginPolicy
from app.security.tokens import SessionAuthority

NO_TELEMETRY: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}


def create_app(
    settings: Settings | None = None,
    *,
    auth: SessionAuthority | None = None,
    request_shutdown: Callable[[], None] | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    authority = auth or SessionAuthority()
    policy = OriginPolicy.for_port(settings.port, (settings.dev_origin,) if settings.dev_origin else ())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = build_container(settings, authority)
        app.state.container = container
        try:
            yield
        finally:
            container.close()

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
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.auth = authority
    app.state.policy = policy
    app.state.request_shutdown = request_shutdown
    app.dependency_overrides[get_settings] = lambda: settings
    install_error_handlers(app)
    app.add_middleware(SecurityMiddleware, policy=lambda: policy, auth=lambda: authority)

    prefix = f"/api/{API_VERSION}"
    app.include_router(system.router, prefix=prefix)
    app.include_router(workspaces.router, prefix=prefix)
    app.include_router(files.router, prefix=prefix)
    app.include_router(editing.router, prefix=prefix)
    app.include_router(structure.router, prefix=prefix)
    app.include_router(quality.router, prefix=prefix)
    app.include_router(matching.router, prefix=prefix)
    app.include_router(reconciliation.router, prefix=prefix)
    app.include_router(exports.router, prefix=prefix)
    app.include_router(auth_routes.api_router, prefix=prefix)
    app.include_router(auth_routes.bootstrap_router)

    # Web mode: serve the locally built SPA from the same origin (ARCHITECTURE.md §3.1).
    dist = settings.web_dist_dir
    if settings.mode == "web" and dist is not None and (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app
