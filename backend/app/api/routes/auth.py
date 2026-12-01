"""Session bootstrap (ADR-017 §4, ADR-035)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import RedirectResponse, Response

from app.api.deps import ContainerDep
from app.api.errors import problem
from app.api.schemas.workspaces import LauncherOtpResponse
from app.security.tokens import CSRF_COOKIE, SESSION_COOKIE, SessionAuthority

bootstrap_router = APIRouter(tags=["auth"])
api_router = APIRouter(prefix="/auth", tags=["auth"])


def _authority(request: Request) -> SessionAuthority:
    auth: SessionAuthority = request.app.state.auth
    return auth


@bootstrap_router.get(
    "/auth/bootstrap",
    status_code=303,
    operation_id="bootstrapSession",
    response_class=RedirectResponse,
    responses={
        303: {"description": "Session cookie set; redirect to /"},
        401: {"description": "Invalid OTP"},
    },
)
def bootstrap(request: Request, otp: Annotated[str, Query(min_length=16, max_length=128)]) -> Response:
    auth = _authority(request)
    tokens = auth.consume_otp(otp)
    if tokens is None:
        if auth.csrf_for(request.cookies.get(SESSION_COOKIE)) is not None:
            return RedirectResponse("/", status_code=303)  # already signed in (e.g. reopened link)
        return problem(
            401,
            "UNAUTHORIZED",
            "errors.security.otpInvalid",
            trace_id=getattr(request.state, "request_id", None),
        )
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(SESSION_COOKIE, tokens.session, httponly=True, samesite="strict", path="/")
    # Readable by the SPA (same origin only) and echoed in X-DataGuard-CSRF.
    resp.set_cookie(CSRF_COOKIE, tokens.csrf, httponly=False, samesite="strict", path="/")
    return resp


@api_router.post(
    "/launcher-otp",
    response_model=LauncherOtpResponse,
    operation_id="issueLauncherOtp",
    include_in_schema=False,
)
def launcher_otp(request: Request, _c: ContainerDep) -> LauncherOtpResponse:
    """A second ``DataGuardExcel.exe`` launch asks the running instance for a fresh OTP
    (authenticated by the lock-file secret in the middleware)."""
    return LauncherOtpResponse(otp=_authority(request).issue_otp())
