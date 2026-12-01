"""Request pipeline guards (ADR-017, ARCHITECTURE.md §13-14). Pure ASGI middleware.

Order for every HTTP request:
1. request id (``X-Request-Id`` response header, ``traceId`` in problems, structlog context)
2. Host allowlist                → 403 HOST_NOT_ALLOWED      (DNS rebinding)
3. Origin allowlist (unsafe)     → 403 ORIGIN_NOT_ALLOWED    (cross-site requests)
4. session cookie (``/api/*``)   → 401 UNAUTHORIZED
5. CSRF header (unsafe ``/api``) → 403 CSRF_FAILED
6. security headers (CSP …) on every response
Public: ``GET /api/v1/system/health``, ``GET /auth/bootstrap`` and the static SPA files.
"""

from __future__ import annotations

import hmac
import time
from collections.abc import Callable
from http.cookies import CookieError, SimpleCookie
from typing import Any

import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from ulid import ULID

from app.api.errors import problem
from app.security.host_origin import UNSAFE_METHODS, OriginPolicy
from app.security.tokens import CSRF_HEADER, LAUNCHER_HEADER, SESSION_COOKIE, SessionAuthority

log = structlog.get_logger("dataguard.http")

CSP = (
    "default-src 'self'; connect-src 'self' http://127.0.0.1:*; img-src 'self' data: blob:; "
    "style-src 'self' 'unsafe-inline'; font-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("Content-Security-Policy", CSP),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Cache-Control", "no-store"),
)

PUBLIC_API_PATHS = frozenset({"/api/v1/system/health"})
LAUNCHER_PATHS = frozenset({"/api/v1/auth/launcher-otp"})


def _session_cookie(headers: Headers) -> str | None:
    raw = headers.get("cookie")
    if not raw:
        return None
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(raw)
    except CookieError:  # malformed cookie header ⇒ treated as absent
        return None
    morsel = jar.get(SESSION_COOKIE)
    return morsel.value if morsel else None


class SecurityMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        policy: Callable[[], OriginPolicy],
        auth: Callable[[], SessionAuthority],
    ) -> None:
        self.app = app
        self._policy = policy
        self._auth = auth

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = str(ULID())
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.perf_counter()
        status_holder: dict[str, int] = {}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-Id"] = request_id
                for name, value in SECURITY_HEADERS:
                    if name == "Cache-Control" and name.lower() in headers:
                        continue
                    headers.setdefault(name, value)
            await send(message)

        structlog.contextvars.bind_contextvars(request_id=request_id)
        try:
            rejection = self._check(scope, request_id)
            if rejection is not None:
                await rejection(scope, receive, send_wrapper)
            else:
                try:
                    await self.app(scope, receive, send_wrapper)
                except Exception as exc:
                    # Handled here (not by Starlette's outer ServerErrorMiddleware) so the 500 still
                    # carries the request id and security headers. No locals/values are logged.
                    log.error("request.unhandled_error", error_type=type(exc).__name__, exc_info=exc)
                    if "status" in status_holder:
                        raise
                    response = problem(500, "INTERNAL_ERROR", "errors.internal", trace_id=request_id)
                    await response(scope, receive, send_wrapper)
        finally:
            # The path only — query strings may carry the bootstrap OTP and are never logged.
            log.info(
                "http.request",
                method=scope["method"],
                path=scope["path"],
                status=status_holder.get("status"),
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
            structlog.contextvars.unbind_contextvars("request_id")

    def _check(self, scope: Scope, request_id: str) -> Any:
        headers = Headers(scope=scope)
        method: str = scope["method"]
        path: str = scope["path"]
        policy = self._policy()
        if not policy.host_allowed(headers.get("host")):
            return problem(403, "HOST_NOT_ALLOWED", "errors.security.hostNotAllowed", trace_id=request_id)
        unsafe = method in UNSAFE_METHODS
        if unsafe and not policy.origin_allowed(headers.get("origin"), headers.get("sec-fetch-site")):
            return problem(403, "ORIGIN_NOT_ALLOWED", "errors.security.originNotAllowed", trace_id=request_id)
        if not path.startswith("/api/") or path in PUBLIC_API_PATHS:
            return None
        auth = self._auth()
        if path in LAUNCHER_PATHS:
            if auth.check_launcher_secret(headers.get(LAUNCHER_HEADER.lower())):
                return None
            return problem(401, "UNAUTHORIZED", "errors.security.unauthorized", trace_id=request_id)
        csrf = auth.csrf_for(_session_cookie(headers))
        if csrf is None:
            return problem(401, "UNAUTHORIZED", "errors.security.unauthorized", trace_id=request_id)
        if unsafe:
            sent = headers.get(CSRF_HEADER.lower())
            if not sent or not hmac.compare_digest(sent, csrf):
                return problem(403, "CSRF_FAILED", "errors.security.csrfFailed", trace_id=request_id)
        return None
