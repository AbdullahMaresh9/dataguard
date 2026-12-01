"""Port for reconciliation sessions (FR-08)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from app.domain.entities.matching import RecordValues
from app.domain.entities.reconciliation import (
    ItemFilter,
    ItemStatus,
    ReconciliationSession,
    ReconItem,
)
from app.domain.interfaces.ports import Page, PageRequest
from app.domain.rules.reconcile import FieldPair


class ReconciliationRepository(Protocol):
    def create_session(
        self,
        workspace_id: str,
        run_id: str,
        fields: Sequence[FieldPair],
        first_rows: tuple[int, int],
    ) -> ReconciliationSession:
        """Builds the session of a completed two-sheet run (returns the existing one if any)."""
        ...

    def get_session(self, workspace_id: str, session_id: str) -> ReconciliationSession: ...

    def session_for_run(self, workspace_id: str, run_id: str) -> ReconciliationSession | None: ...

    def list_items(
        self, workspace_id: str, session_id: str, f: ItemFilter, page: PageRequest
    ) -> tuple[Page[ReconItem], dict[str, RecordValues]]: ...

    def get_items(self, workspace_id: str, item_ids: Sequence[str]) -> list[ReconItem]: ...

    def set_item_status(
        self, workspace_id: str, item_id: str, status: ItemStatus, reason: str | None
    ) -> ReconItem: ...
