"""DTOs for the grid editor: views, locate, search, undo/redo, restore-original
(API_CONTRACTS.md §6, §11)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.api.schemas.files import CellValueDto, RowDto
from app.application.use_cases.editing import SearchPage
from app.domain.entities.editing import (
    ColumnFilter,
    FilterOp,
    HistoryEntry,
    HistoryState,
    HistoryStepResult,
    LocateResult,
    SortKey,
    ViewInfo,
    ViewSpec,
)
from app.domain.entities.operations import RecordView
from app.domain.value_objects.cell import cell_ref

FilterOpDto = Literal[
    "contains",
    "notContains",
    "equals",
    "notEqual",
    "startsWith",
    "endsWith",
    "blank",
    "notBlank",
    "gt",
    "gte",
    "lt",
    "lte",
]


class SortKeyDto(ApiModel):
    col: int = Field(ge=1, le=16_384)
    desc: bool = False


class ColumnFilterDto(ApiModel):
    col: int = Field(ge=1, le=16_384)
    op: FilterOpDto
    value: str = Field(default="", max_length=200)


class ViewRequest(ApiModel):
    """Empty request = the sheet in natural row order. Sorted/filtered views leave out the header
    row (the grid shows it as column titles)."""

    sort: list[SortKeyDto] = Field(default_factory=list, max_length=3)
    filters: list[ColumnFilterDto] = Field(default_factory=list, max_length=10)
    search: str | None = Field(default=None, max_length=200)
    edited_only: bool = False

    def to_domain(self) -> ViewSpec:
        return ViewSpec(
            sort=tuple(SortKey(k.col, k.desc) for k in self.sort),
            filters=tuple(ColumnFilter(f.col, FilterOp(f.op), f.value) for f in self.filters),
            search=self.search.strip() if self.search and self.search.strip() else None,
            edited_only=self.edited_only,
        )


class ViewDto(ApiModel):
    view_id: str
    worksheet_id: str
    row_count: int
    natural: bool

    @classmethod
    def of(cls, v: ViewInfo) -> ViewDto:
        return cls(view_id=v.id, worksheet_id=v.worksheet_id, row_count=v.row_count, natural=v.spec.natural)


class OriginalCellDto(ApiModel):
    col: int
    value: CellValueDto


class ViewRowDto(RowDto):
    originals: list[OriginalCellDto] = Field(
        default_factory=list, description="Original values of the edited columns (show-original mode)"
    )

    @classmethod
    def of_view(cls, r: RecordView, stale: bool) -> ViewRowDto:
        base = RowDto.of(r, stale)
        return cls(
            record_uid=base.record_uid,
            row=base.row,
            cells=base.cells,
            edited=base.edited,
            originals=[OriginalCellDto(col=c, value=CellValueDto.of(r.original_at(c))) for c in base.edited],
        )


class ViewRowBlockDto(ApiModel):
    view_id: str
    worksheet_id: str
    start: int
    end: int
    row_count: int
    rows: list[ViewRowDto]


class LocateDto(ApiModel):
    row: int
    col: int
    ref: str
    record_uid: str | None = None
    view_index: int | None = None

    @classmethod
    def of(cls, r: LocateResult) -> LocateDto:
        return cls(
            row=r.row, col=r.col, ref=cell_ref(r.row, r.col), record_uid=r.record_uid, view_index=r.view_index
        )


class SearchRequest(ApiModel):
    q: str = Field(min_length=1, max_length=200)
    after_row: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)


class SearchHitDto(ApiModel):
    record_uid: str
    row: int
    col: int
    ref: str
    text: str


class SearchPageDto(ApiModel):
    items: list[SearchHitDto]
    next_after_row: int | None = None

    @classmethod
    def of(cls, p: SearchPage) -> SearchPageDto:
        return cls(
            items=[
                SearchHitDto(record_uid=h.record_uid, row=h.row, col=h.col, ref=h.ref, text=h.text)
                for h in p.hits
            ],
            next_after_row=p.next_after_row,
        )


class HistoryEntryDto(ApiModel):
    operation_id: str
    type: str
    file_id: str | None = None
    file_name: str | None = None
    item_count: int
    created_at: str
    saved: bool

    @classmethod
    def of(cls, e: HistoryEntry) -> HistoryEntryDto:
        return cls(
            operation_id=e.operation_id,
            type=e.op_type,
            file_id=e.file_id,
            file_name=e.file_name,
            item_count=e.item_count,
            created_at=e.created_at,
            saved=e.saved,
        )


class HistoryDto(ApiModel):
    undo: list[HistoryEntryDto]
    redo: list[HistoryEntryDto]
    can_undo: bool
    can_redo: bool
    revision: int

    @classmethod
    def of(cls, h: HistoryState) -> HistoryDto:
        return cls(
            undo=[HistoryEntryDto.of(e) for e in h.undo],
            redo=[HistoryEntryDto.of(e) for e in h.redo],
            can_undo=bool(h.undo),
            can_redo=bool(h.redo),
            revision=h.revision,
        )


class HistoryStepRequest(ApiModel):
    workspace_id: str = Field(min_length=1, max_length=64)


class HistoryStepDto(ApiModel):
    operation_id: str
    direction: Literal["undo", "redo"]
    mode: Literal["reverted", "compensation"]
    compensation_id: str | None = None
    file_id: str | None = None
    cells: int
    revision: int

    @classmethod
    def of(cls, r: HistoryStepResult) -> HistoryStepDto:
        return cls(
            operation_id=r.operation.id,
            direction=r.direction,
            mode=r.mode,
            compensation_id=r.compensation_id,
            file_id=r.file_id,
            cells=r.cells,
            revision=r.revision,
        )


class RestorePreviewDto(ApiModel):
    edited_cells: int
    pending_changes: int
    version_no: int


class RestoreRequest(ApiModel):
    confirm: bool = False
    reason: str | None = Field(default=None, max_length=1000)
