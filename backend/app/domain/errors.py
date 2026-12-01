"""Domain error hierarchy (ARCHITECTURE.md §14).

Errors carry a stable machine ``code`` and an i18n ``message_key`` (the backend never returns
translated text, API_CONTRACTS.md §1). Mapping to HTTP status happens in ``app.api.errors`` only.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar


class DomainError(Exception):
    code: ClassVar[str] = "DOMAIN_ERROR"
    message_key: ClassVar[str] = "errors.domain"

    def __init__(self, detail: str = "", params: Mapping[str, Any] | None = None) -> None:
        super().__init__(detail or self.code)
        self.detail = detail or self.code
        self.params: dict[str, Any] = dict(params or {})


class NotFoundError(DomainError):
    code = "NOT_FOUND"
    message_key = "errors.notFound"


class ValidationFailedError(DomainError):
    code = "VALIDATION_ERROR"
    message_key = "errors.validation"


class WorkspaceNameTakenError(DomainError):
    code = "WORKSPACE_NAME_TAKEN"
    message_key = "errors.workspace.nameTaken"


class WorkspaceUnavailableError(DomainError):
    """The registry entry exists but its folder/database is missing or failed its integrity check."""

    code = "WORKSPACE_UNAVAILABLE"
    message_key = "errors.workspace.unavailable"


class WorkspaceArchivedError(DomainError):
    code = "WORKSPACE_ARCHIVED"
    message_key = "errors.workspace.archived"


class ConcurrencyConflictError(DomainError):
    code = "CONCURRENCY_CONFLICT"
    message_key = "errors.concurrency"

    def __init__(self, current_revision: int) -> None:
        super().__init__("revision mismatch", {"currentRevision": current_revision})
        self.current_revision = current_revision


class PreconditionRequiredError(DomainError):
    code = "PRECONDITION_REQUIRED"
    message_key = "errors.preconditionRequired"


class JobNotCancellableError(DomainError):
    code = "JOB_NOT_CANCELLABLE"
    message_key = "errors.job.notCancellable"


class PathNotAllowedError(DomainError):
    code = "PATH_NOT_ALLOWED"
    message_key = "errors.pathNotAllowed"


class FileTooLargeError(DomainError):
    code = "FILE_TOO_LARGE"
    message_key = "errors.fileTooLarge"


class IntegrityViolationError(DomainError):
    """Stored bytes or database content do not match what was recorded (never silently ignored)."""

    code = "INTEGRITY_VIOLATION"
    message_key = "errors.integrityViolation"


class JobCancelledError(Exception):
    """Raised inside a job when cancellation was requested (cooperative cancellation, ADR-015)."""
