"""DTOs for files, workbooks, worksheets, operations and saves (API_CONTRACTS.md §3, §5, §6, §10, §11)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.application.use_cases.files import (
    CellDetail,
    ManifestSummary,
    RejectedUpload,
    RiskAssessment,
    UploadedFile,
    WorksheetDetail,
)
from app.domain.entities.files import RiskFlag, SourceFile, Worksheet, WorksheetColumn
from app.domain.entities.operations import NewOperationItem, Operation, RecordView
from app.domain.value_objects.cell import CellValue, cell_ref

CellTypeDto = Literal["z", "s", "n", "b", "d", "e", "f"]
FileStatusDto = Literal["new", "analyzing", "analyzed", "has_issues", "processed", "failed", "removed"]
FileFormatDto = Literal["xlsx", "xlsm", "csv", "xls"]
CompatibilityDto = Literal["full", "limited", "read_only", "blocked"]


class CellValueDto(ApiModel):
    """Typed cell value. ``raw`` is the literal stored text (no precision loss)."""

    t: CellTypeDto
    raw: str | None = None
    rich: bool | None = None
    serial: str | None = None
    formula: str | None = None
    cached: CellValueDto | None = None
    kind: Literal["normal", "shared", "array"] | None = None
    stale: bool | None = None
    style_id: int | None = None

    @classmethod
    def of(cls, v: CellValue | None, *, stale: bool = False) -> CellValueDto:
        if v is None:
            return cls(t="z")
        return cls(
            t=v.t,
            raw=v.raw if v.t not in ("z", "f") else None,
            rich=True if v.rich else None,
            serial=v.serial,
            formula=v.formula,
            cached=CellValueDto.of(v.cached) if v.cached is not None else None,
            kind=v.kind,
            stale=True if stale and v.t == "f" else None,
            style_id=v.style,
        )

    def to_domain(self) -> CellValue:
        return CellValue(t=self.t, raw=self.raw or "", formula=self.formula, serial=self.serial)


class VersionDto(ApiModel):
    id: str
    version_no: int
    sha256: str


class FileErrorDto(ApiModel):
    code: str
    message_key: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class SourceFileDto(ApiModel):
    id: str
    display_name: str
    original_filename: str
    format: FileFormatDto
    sha256: str
    size_bytes: int
    status: FileStatusDto
    compatibility: CompatibilityDto | None = None
    sheet_count: int | None = None
    record_count: int | None = None
    duplicate_of: str | None = None
    current_version: VersionDto | None = None
    pending_changes: int
    error: FileErrorDto | None = None
    warnings: list[str] = Field(default_factory=list)
    created_at: str

    @classmethod
    def of(cls, f: SourceFile, duplicate_of: str | None = None) -> SourceFileDto:
        v = f.current_version
        err = f.error
        return cls(
            id=f.id,
            display_name=f.display_name,
            original_filename=f.original_filename,
            format=f.format.value,
            sha256=f.sha256,
            size_bytes=f.size_bytes,
            status=f.status.value,
            compatibility=f.compatibility.value if f.compatibility else None,
            sheet_count=f.sheet_count,
            record_count=f.record_count,
            duplicate_of=duplicate_of,
            current_version=VersionDto(id=v.id, version_no=v.version_no, sha256=v.sha256) if v else None,
            pending_changes=f.pending_changes,
            error=FileErrorDto(
                code=str(err.get("code", "")),
                message_key=err.get("messageKey"),
                params=dict(err.get("params") or {}),
            )
            if err
            else None,
            warnings=list(f.warnings),
            created_at=f.created_at,
        )


class SourceFilePage(ApiModel):
    items: list[SourceFileDto]
    next_cursor: str | None = None


class RejectedUploadDto(ApiModel):
    filename: str
    code: str
    message_key: str
    params: dict[str, Any]

    @classmethod
    def of(cls, r: RejectedUpload) -> RejectedUploadDto:
        return cls(
            filename=r.filename, code=r.error.code, message_key=r.error.message_key, params=r.error.params
        )


class UploadAccepted(ApiModel):
    files: list[SourceFileDto]
    rejected: list[RejectedUploadDto]
    job_id: str | None

    @classmethod
    def build(
        cls, files: list[UploadedFile], rejected: list[RejectedUpload], job_id: str | None
    ) -> UploadAccepted:
        return cls(
            files=[SourceFileDto.of(u.file, u.duplicate_of) for u in files],
            rejected=[RejectedUploadDto.of(r) for r in rejected],
            job_id=job_id,
        )


class RemoveFileRequest(ApiModel):
    confirm: bool = False


class ImportHistoryEntryDto(ApiModel):
    id: str
    action: str
    sha256: str
    at: str
    detail: dict[str, Any] | None = None


class ManifestSummaryDto(ApiModel):
    file_id: str
    version_id: str
    version_no: int
    sha256: str
    format: FileFormatDto
    sheet_count: int
    formula_count: int
    date1904: bool
    features: dict[str, Any]
    flags: list[str]
    warnings: list[str]

    @classmethod
    def of(cls, m: ManifestSummary) -> ManifestSummaryDto:
        s = m.summary
        return cls(
            file_id=m.file_id,
            version_id=m.version_id,
            version_no=m.version_no,
            sha256=m.sha256,
            format=m.format.value,
            sheet_count=int(s.get("sheetCount", 0)),
            formula_count=int(s.get("formulaCount", 0)),
            date1904=bool(s.get("date1904")),
            features=dict(s.get("features") or {}),
            flags=list(s.get("flags") or []),
            warnings=list(s.get("warnings") or []),
        )


class RiskFeatureDto(ApiModel):
    feature: str
    present: bool = True
    count: int | None = None
    cell_edit: Literal["OK", "WARN", "BLOCK"]
    reason_key: str
    sheet: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class RiskAssessmentDto(ApiModel):
    file_id: str
    version_id: str
    overall: Literal["OK", "WARN", "READ_ONLY", "BLOCKED"]
    compatibility: CompatibilityDto
    features: list[RiskFeatureDto]

    @classmethod
    def of(cls, r: RiskAssessment) -> RiskAssessmentDto:
        level = {"info": "OK", "warn": "WARN", "block": "BLOCK"}
        return cls(
            file_id=r.file_id,
            version_id=r.version_id,
            overall=r.overall,
            compatibility=r.compatibility.value,
            features=[
                RiskFeatureDto(
                    feature=f.feature,
                    count=f.count,
                    cell_edit=level[f.level.value],
                    reason_key=f.reason_key,
                    sheet=f.sheet,
                    params=f.params,
                )
                for f in r.features
            ],
        )


class WorksheetDto(ApiModel):
    id: str
    file_id: str
    index: int
    name: str
    state: str
    kind: str
    dimension: str | None
    max_row: int
    max_col: int
    header_row: int | None
    data_first_row: int | None
    data_last_row: int | None
    is_rtl: bool
    is_protected: bool
    editable: bool
    not_editable_reason: str | None
    record_count: int
    features: dict[str, Any]

    @classmethod
    def of(cls, w: Worksheet) -> WorksheetDto:
        f = w.features
        public = {
            "mergeCells": len(f.get("mergeCells", [])),
            "tables": len(f.get("tables", [])),
            "dataValidations": len(f.get("dataValidations", [])),
            "conditionalFormatting": len(f.get("conditionalFormatting", [])),
            "arrayFormulas": len(f.get("arrayRanges", [])),
            "formulaCount": int(f.get("formulaCount", 0) or 0),
            "richTextCells": int(f.get("richTextCells", 0) or 0),
            "longNumbers": int(f.get("longNumbers", 0) or 0),
            "hiddenCols": len(f.get("hiddenCols", [])),
            "autoFilter": bool(f.get("autoFilter")),
            "comments": bool(f.get("comments")),
            "drawing": bool(f.get("drawing")),
            "frozenPane": f.get("pane") or None,
        }
        return cls(
            id=w.id,
            file_id=w.file_id,
            index=w.index,
            name=w.name,
            state=w.state,
            kind=str(f.get("kind", "worksheet")),
            dimension=w.dimension,
            max_row=w.max_row,
            max_col=w.max_col,
            header_row=w.header_row,
            data_first_row=w.data_first_row,
            data_last_row=w.data_last_row,
            is_rtl=w.is_rtl,
            is_protected=w.is_protected,
            editable=w.editable,
            not_editable_reason=f.get("notEditableReason"),
            record_count=w.record_count,
            features=public,
        )


class WorksheetColumnDto(ApiModel):
    index: int
    letter: str
    header: str | None
    inferred_type: str | None
    hidden: bool
    non_empty: int

    @classmethod
    def of(cls, c: WorksheetColumn) -> WorksheetColumnDto:
        return cls(
            index=c.col_index,
            letter=c.letter,
            header=c.header,
            inferred_type=c.inferred_type,
            hidden=c.is_hidden,
            non_empty=c.non_empty,
        )


class WorksheetDetailDto(ApiModel):
    worksheet: WorksheetDto
    columns: list[WorksheetColumnDto]

    @classmethod
    def of(cls, d: WorksheetDetail) -> WorksheetDetailDto:
        return cls(
            worksheet=WorksheetDto.of(d.worksheet), columns=[WorksheetColumnDto.of(c) for c in d.columns]
        )


class HeaderRequest(ApiModel):
    header_row: int | None = Field(default=None, ge=1, le=1_048_576)


class RowDto(ApiModel):
    record_uid: str
    row: int
    cells: list[CellValueDto]
    edited: list[int] = Field(
        default_factory=list, description="1-based columns that differ from the original"
    )

    @classmethod
    def of(cls, r: RecordView, stale: bool) -> RowDto:
        width = max(len(r.current), len(r.original))
        edited = []
        for i in range(width):
            a = r.original[i] if i < len(r.original) else None
            b = r.current[i] if i < len(r.current) else None
            a_empty = a is None or a.is_empty
            b_empty = b is None or b.is_empty
            if a_empty != b_empty or (
                a is not None and b is not None and not a_empty and not a.same_content(b)
            ):
                edited.append(i + 1)
        return cls(
            record_uid=r.uid,
            row=r.row,
            cells=[CellValueDto.of(c, stale=stale) for c in r.current],
            edited=edited,
        )


class RowBlockDto(ApiModel):
    worksheet_id: str
    start_row: int
    end_row: int
    rows: list[RowDto]


class CellDetailDto(ApiModel):
    worksheet_id: str
    ref: str
    row: int
    col: int
    record_uid: str | None
    original: CellValueDto
    current: CellValueDto
    edited: bool

    @classmethod
    def of(cls, c: CellDetail, stale: bool) -> CellDetailDto:
        return cls(
            worksheet_id=c.worksheet_id,
            ref=c.ref,
            row=c.row,
            col=c.col,
            record_uid=c.record_uid,
            original=CellValueDto.of(c.original),
            current=CellValueDto.of(c.current, stale=stale),
            edited=c.edited,
        )


class CellSetItemDto(ApiModel):
    record_uid: str = Field(min_length=1, max_length=64)
    col: int = Field(ge=1, le=16_384)
    new_value: CellValueDto


class OperationRequest(ApiModel):
    type: Literal["cell_set"]
    items: list[CellSetItemDto] = Field(min_length=1, max_length=10_000)
    reason: str | None = Field(default=None, max_length=1000)
    acknowledged_risks: list[str] = Field(default_factory=list, max_length=50)
    workspace_id: str = Field(min_length=1, max_length=64)


class ImpactLocationDto(ApiModel):
    file_id: str
    worksheet_id: str
    sheet: str
    record_uid: str
    row: int
    col: int
    ref: str


class ImpactCellDto(ApiModel):
    location: ImpactLocationDto
    old_value: CellValueDto | None
    new_value: CellValueDto


class OperationImpactDto(ApiModel):
    file_id: str | None
    cells_changed: int
    sample: list[ImpactCellDto]


class OperationRiskDto(ApiModel):
    code: str
    level: str
    reason_key: str
    sheet: str | None
    row: int | None = None
    col: int | None = None


class OperationDto(ApiModel):
    id: str
    seq: int
    type: str
    status: str
    approval: str
    reason: str | None
    file_id: str | None
    item_count: int
    created_at: str
    revision: int
    save_id: str | None = None
    destructive: bool = False
    applied_at: str | None = None
    # Previewed operations only (merge_fields / reconcile_apply): what approval would change.
    impact: OperationImpactDto | None = None
    risks: list[OperationRiskDto] | None = None
    confirmation_token: str | None = None

    @classmethod
    def of(cls, o: Operation) -> OperationDto:
        return cls(
            id=o.id,
            seq=o.seq,
            type=o.op_type,
            status=o.status,
            approval=o.approval,
            reason=o.reason,
            file_id=o.file_id,
            item_count=o.item_count,
            created_at=o.created_at,
            revision=o.revision,
            save_id=o.save_id,
            destructive=o.destructive,
            applied_at=o.applied_at,
        )

    @classmethod
    def preview(
        cls,
        o: Operation,
        items: Sequence[NewOperationItem],
        cells_changed: int,
        risks: Sequence[RiskFlag],
        token: str | None,
    ) -> OperationDto:
        impact = OperationImpactDto(
            file_id=o.file_id,
            cells_changed=cells_changed,
            sample=[
                ImpactCellDto(
                    location=ImpactLocationDto(
                        file_id=i.file_id,
                        worksheet_id=i.worksheet_id,
                        sheet=i.sheet_name,
                        record_uid=i.record_uid,
                        row=i.row,
                        col=i.col,
                        ref=cell_ref(i.row, i.col),
                    ),
                    old_value=CellValueDto.of(i.old) if i.old is not None else None,
                    new_value=CellValueDto.of(i.new),
                )
                for i in items
            ],
        )
        flags = [
            OperationRiskDto(
                code=r.code,
                level=r.level.value,
                reason_key=r.reason_key,
                sheet=r.sheet,
                row=r.params.get("row"),
                col=r.params.get("col"),
            )
            for r in risks
        ]
        return cls.of(o).model_copy(update={"impact": impact, "risks": flags, "confirmation_token": token})


class SaveAccepted(ApiModel):
    job_id: str
    save_id: str


class SaveStatusDto(ApiModel):
    id: str
    file_id: str
    state: Literal["writing", "verified", "committed", "aborted"]
    base_version_id: str
    new_version_id: str | None = None
    new_version_no: int | None = None
    error: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    created_at: str
    updated_at: str
