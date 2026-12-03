"""DTOs for whole-row/column deletion (API_CONTRACTS.md §6.4, Phase 8.1)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.domain.entities.structure import StructureEditInfo


class StructureRequestDto(ApiModel):
    worksheet_id: str = Field(min_length=1, max_length=64)
    axis: Literal["row", "col"]
    indexes: list[int] = Field(min_length=1, max_length=5000)


class StructureApplyDto(StructureRequestDto):
    confirm: bool = False


class StructureUndoDto(ApiModel):
    edit_id: str = Field(min_length=1, max_length=64)


class StructureFindingDto(ApiModel):
    code: str
    message_key: str
    params: dict[str, Any]


class RemovedSampleDto(ApiModel):
    index: int
    values: list[str]


class RemovedDto(ApiModel):
    non_empty_cells: int
    records: int
    headers: list[str]
    samples: list[RemovedSampleDto]


class StructurePreviewDto(ApiModel):
    file_id: str
    worksheet_id: str
    sheet: str
    axis: Literal["row", "col"]
    indexes: list[int]
    blockers: list[StructureFindingDto]
    warnings: list[StructureFindingDto]
    adjustments: dict[str, int]
    removed: RemovedDto
    can_apply: bool

    @classmethod
    def of(cls, p: dict[str, Any]) -> StructurePreviewDto:
        return cls.model_validate(p)


class StructureEditDto(ApiModel):
    id: str
    file_id: str
    worksheet_id: str
    axis: Literal["row", "col"]
    indexes: list[int]
    status: str
    created_at: str
    undoable: bool

    @classmethod
    def of(cls, e: StructureEditInfo) -> StructureEditDto:
        return cls(
            id=e.id,
            file_id=e.file_id,
            worksheet_id=e.worksheet_id,
            axis=e.axis.value,
            indexes=list(e.indexes),
            status=e.status,
            created_at=e.created_at,
            undoable=e.undoable,
        )
