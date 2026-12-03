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


class UnsupportedFormatError(DomainError):
    """XLSB, ODS, Strict OOXML, encrypted or unknown content (EXCEL_PRESERVATION.md §3)."""

    code = "UNSUPPORTED_FORMAT"
    message_key = "errors.file.unsupportedFormat"


class UnsafeArchiveError(DomainError):
    """Zip bomb, dangerous part names, DTD/entities in XML."""

    code = "UNSAFE_ARCHIVE"
    message_key = "errors.file.unsafeArchive"


class CorruptFileError(DomainError):
    code = "CORRUPT_FILE"
    message_key = "errors.file.corrupt"


class DuplicateFileError(DomainError):
    code = "DUPLICATE_FILE"
    message_key = "errors.file.duplicate"


class PreservationRiskBlockedError(DomainError):
    code = "PRESERVATION_RISK_BLOCKED"
    message_key = "errors.preservation.blocked"


class SaveInProgressError(DomainError):
    code = "SAVE_IN_PROGRESS"
    message_key = "errors.save.inProgress"


class ConfirmationRequiredError(DomainError):
    code = "CONFIRMATION_REQUIRED"
    message_key = "errors.confirmationRequired"


class FileNotEditableError(DomainError):
    """Read-only format (XLS) or a sheet whose structure cannot be patched safely."""

    code = "FILE_NOT_EDITABLE"
    message_key = "errors.file.notEditable"


class VerificationFailedError(DomainError):
    """The written file did not match the expected diff; nothing was committed."""

    code = "SAVE_VERIFICATION_FAILED"
    message_key = "errors.save.verificationFailed"


class NothingToUndoError(DomainError):
    """The undo (or redo) stack is empty."""

    code = "NOTHING_TO_UNDO"
    message_key = "errors.history.empty"


class UndoNotPossibleError(DomainError):
    """The previous values cannot be put back (e.g. a formula whose text is unknown)."""

    code = "UNDO_NOT_POSSIBLE"
    message_key = "errors.history.notPossible"


class StaleProposalError(DomainError):
    """The cell changed after the cleaning proposal was generated (API_CONTRACTS.md §2)."""

    code = "STALE_PROPOSAL"
    message_key = "errors.cleaning.stale"


class RunNotReadyError(DomainError):
    """The run is still working, failed, was cancelled or superseded by a newer run."""

    code = "RUN_NOT_READY"
    message_key = "errors.quality.runNotReady"


class ProfileNameTakenError(DomainError):
    code = "PROFILE_NAME_TAKEN"
    message_key = "errors.quality.profileNameTaken"


class BlockingRequiredError(DomainError):
    """A matching profile without blocking keys on data too large for an all-to-all comparison."""

    code = "BLOCKING_REQUIRED"
    message_key = "errors.matching.blockingRequired"


class TooManyPairsError(DomainError):
    """Blocking still produces more candidate pairs than the engine compares in one run."""

    code = "TOO_MANY_PAIRS"
    message_key = "errors.matching.tooManyPairs"


class UnresolvedConflictError(DomainError):
    """A merge where a field differs between the two records and no source was chosen (BR-06)."""

    code = "UNRESOLVED_CONFLICT"
    message_key = "errors.merge.unresolved"


class ConfirmationMismatchError(DomainError):
    """The confirmation token does not match the current preview (the data changed since)."""

    code = "CONFIRMATION_MISMATCH"
    message_key = "errors.operations.confirmationMismatch"


class UnsavedChangesError(DomainError):
    """Exports copy a saved version only; the file still has pending (unsaved) changes."""

    code = "UNSAVED_CHANGES"
    message_key = "errors.export.unsavedChanges"


class ExportVerificationFailedError(DomainError):
    """The exported file failed its verification; nothing was published (FR-12.04)."""

    code = "EXPORT_VERIFICATION_FAILED"
    message_key = "errors.export.verificationFailed"


class ExportSourceChangedError(DomainError):
    """The file was saved again after the export was requested; request a new export."""

    code = "EXPORT_SOURCE_CHANGED"
    message_key = "errors.export.sourceChanged"


class ExportNotReadyError(DomainError):
    """The export has not completed, failed, or its downloadable copy was cleaned up."""

    code = "EXPORT_NOT_READY"
    message_key = "errors.export.notReady"


class ExportTargetError(DomainError):
    """The export folder cannot be used (missing, not a folder, not writable, inside app data)."""

    code = "EXPORT_TARGET_INVALID"
    message_key = "errors.export.targetInvalid"


class RecordsChangedError(DomainError):
    """Records of this result changed after the matching run (edited, merged, deleted rows)."""

    code = "RECORDS_CHANGED"
    message_key = "errors.matching.recordsChanged"
