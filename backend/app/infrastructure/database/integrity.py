"""Full workspace integrity check, run as a cancellable job (DATABASE.md §7)."""

from __future__ import annotations

from typing import Any

from app.domain.errors import JobCancelledError
from app.domain.interfaces.ports import JobContext
from app.infrastructure.database import audit_store
from app.infrastructure.database.workspace_store import SqliteWorkspaceRepository


class SqliteIntegrityChecker:
    def __init__(self, repo: SqliteWorkspaceRepository) -> None:
        self._repo = repo

    @staticmethod
    def _checkpoint(ctx: JobContext) -> None:
        if ctx.cancel_requested:
            raise JobCancelledError

    def check(self, workspace_id: str, ctx: JobContext) -> dict[str, Any]:
        db = self._repo.workspace_db(workspace_id)
        ctx.report(0.05, "integrity.sqlite")
        problems = db.integrity_check()
        self._checkpoint(ctx)
        ctx.report(0.5, "integrity.foreignKeys")
        fk_violations = len(db.foreign_key_violations())
        self._checkpoint(ctx)
        ctx.report(0.75, "integrity.auditChain")
        chain = audit_store.verify(db)
        ok = not problems and fk_violations == 0 and chain.valid
        ctx.report(1.0, "integrity.done")
        return {
            "ok": ok,
            "sqliteIntegrityOk": not problems,
            "sqliteMessages": problems[:20],
            "foreignKeyViolations": fk_violations,
            "auditChain": {
                "valid": chain.valid,
                "checked": chain.checked,
                "firstBrokenSeq": chain.first_broken_seq,
            },
        }
