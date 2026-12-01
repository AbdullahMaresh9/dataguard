"""NFR-01: no telemetry. FastAPI depends on opentelemetry-api; it must stay inert."""

from importlib.metadata import distributions

import pytest
from fastapi import FastAPI

from app.core.config import Settings
from app.main import create_app

FORBIDDEN_DIST_PREFIXES = (
    "opentelemetry-sdk",
    "opentelemetry-exporter",
    "opentelemetry-instrumentation",
    "sentry",
)


def _native(app: FastAPI) -> object:
    return app._native_telemetry


def test_fastapi_native_telemetry_disabled_even_if_env_requests_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector.invalid:4318")
    app = create_app(Settings(mode="test", web_dist_dir=None))
    native = _native(app)
    assert native.enabled() is False  # type: ignore[attr-defined]
    cfg = app._telemetry
    assert not any(cfg[k] for k in ("tracing", "metrics", "logs", "operation_spans", "auto_configure"))


def test_no_telemetry_sdk_or_exporter_installed() -> None:
    names = sorted({(d.metadata["Name"] or "").lower() for d in distributions()})
    offenders = [n for n in names if n.startswith(FORBIDDEN_DIST_PREFIXES)]
    assert offenders == [], offenders
