"""RFC 9457 Problem Details (API_CONTRACTS.md §2). The only place mapping domain errors to HTTP."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.domain.errors import DomainError

PROBLEM_JSON = "application/problem+json"

STATUS_BY_CODE: dict[str, int] = {
    "VALIDATION_ERROR": 422,
    "NOT_FOUND": 404,
    "WORKSPACE_NAME_TAKEN": 409,
    "WORKSPACE_UNAVAILABLE": 409,
    "WORKSPACE_ARCHIVED": 409,
    "CONCURRENCY_CONFLICT": 412,
    "PRECONDITION_REQUIRED": 428,
    "JOB_NOT_CANCELLABLE": 409,
    "PATH_NOT_ALLOWED": 403,
    "FILE_TOO_LARGE": 413,
    "INTEGRITY_VIOLATION": 500,
    "UNSUPPORTED_FORMAT": 415,
    "UNSAFE_ARCHIVE": 422,
    "CORRUPT_FILE": 422,
    "DUPLICATE_FILE": 409,
    "PRESERVATION_RISK_BLOCKED": 409,
    "SAVE_IN_PROGRESS": 409,
    "CONFIRMATION_REQUIRED": 409,
    "FILE_NOT_EDITABLE": 409,
    "NOTHING_TO_UNDO": 409,
    "UNDO_NOT_POSSIBLE": 409,
    "SAVE_VERIFICATION_FAILED": 500,
    "STALE_PROPOSAL": 409,
    "RUN_NOT_READY": 409,
    "PROFILE_NAME_TAKEN": 409,
    "BLOCKING_REQUIRED": 422,
    "TOO_MANY_PAIRS": 422,
    "UNRESOLVED_CONFLICT": 409,
    "CONFIRMATION_MISMATCH": 409,
    "UNSAVED_CHANGES": 409,
    "EXPORT_VERIFICATION_FAILED": 500,
    "EXPORT_SOURCE_CHANGED": 409,
    "EXPORT_NOT_READY": 409,
    "EXPORT_TARGET_INVALID": 422,
    "RECORDS_CHANGED": 409,
}

_HTTP_CODES: dict[int, tuple[str, str]] = {
    404: ("NOT_FOUND", "errors.notFound"),
    405: ("METHOD_NOT_ALLOWED", "errors.methodNotAllowed"),
    401: ("UNAUTHORIZED", "errors.unauthorized"),
}


def problem(
    status: int,
    code: str,
    message_key: str,
    *,
    title: str | None = None,
    params: dict[str, Any] | None = None,
    details: list[dict[str, Any]] | None = None,
    trace_id: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": f"https://dataguard.local/problems/{code.lower().replace('_', '-')}",
        "title": title or code.replace("_", " ").capitalize(),
        "status": status,
        "code": code,
        "messageKey": message_key,
        "params": params or {},
    }
    if details:
        body["details"] = details
    if trace_id:
        body["traceId"] = trace_id
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def _trace(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


async def _domain_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    status = STATUS_BY_CODE.get(exc.code, 400)
    headers = None
    current = exc.params.get("currentRevision")
    if exc.code == "CONCURRENCY_CONFLICT" and isinstance(current, int):
        headers = {"ETag": f'"{current}"'}
    return problem(
        status,
        exc.code,
        exc.message_key,
        title=exc.detail,
        params=exc.params,
        trace_id=_trace(request),
        headers=headers,
    )


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    details = [
        {"loc": [str(p) for p in err.get("loc", ())], "type": err.get("type", "")} for err in exc.errors()
    ]  # `input` is deliberately omitted: it may contain user data
    return problem(422, "VALIDATION_ERROR", "errors.validation", details=details, trace_id=_trace(request))


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code, key = _HTTP_CODES.get(exc.status_code, ("HTTP_ERROR", "errors.http"))
    return problem(exc.status_code, code, key, trace_id=_trace(request))


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
