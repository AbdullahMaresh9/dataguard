"""Composition root: builds the object graph for one server process (ADR-001).

The API layer only sees ``Container`` and application services; it never imports infrastructure.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field

from app.application.use_cases.cleaning import CleaningService
from app.application.use_cases.editing import GridService, HistoryService
from app.application.use_cases.exports import EXPORT_FAULT_POINTS, ExportService
from app.application.use_cases.files import FileService
from app.application.use_cases.matching import MatchingService
from app.application.use_cases.operations import OperationService
from app.application.use_cases.quality_common import FieldService
from app.application.use_cases.reconciliation import ReconciliationService
from app.application.use_cases.save import FAULT_POINTS, SaveService
from app.application.use_cases.structure import StructureService
from app.application.use_cases.validation import ValidationService
from app.application.use_cases.workspaces import WorkspaceService
from app.core.config import Settings
from app.infrastructure.clock_ids import new_id, utc_now_iso
from app.infrastructure.database.audit_store import SqliteAuditReader
from app.infrastructure.database.edit_store import SqliteEditRepository
from app.infrastructure.database.export_store import SqliteExportRepository
from app.infrastructure.database.file_store import SqliteFileRepository
from app.infrastructure.database.integrity import SqliteIntegrityChecker
from app.infrastructure.database.matching_store import SqliteMatchingRepository
from app.infrastructure.database.quality_store import SqliteQualityRepository
from app.infrastructure.database.reconciliation_store import SqliteReconciliationRepository
from app.infrastructure.database.settings_store import SqliteAppSettings
from app.infrastructure.database.structure_store import SqliteStructureRepository
from app.infrastructure.database.workspace_store import SqliteWorkspaceRepository
from app.infrastructure.excel.engine import ExcelEngine, ExcelStructureWriter
from app.infrastructure.excel.export_writer import ExcelExportWriter
from app.infrastructure.filesystem.export_files import LocalExportFiles
from app.infrastructure.filesystem.workspace_files import LocalWorkspaceFiles
from app.infrastructure.matching.engine import RapidFuzzEngine
from app.security.host_origin import OriginPolicy
from app.security.tokens import SessionAuthority
from app.workers.job_runner import ThreadJobRunner


@dataclass(slots=True)
class Container:
    settings: Settings
    auth: SessionAuthority
    policy: OriginPolicy
    workspaces: WorkspaceService
    files: FileService
    operations: OperationService
    saves: SaveService
    grid: GridService
    history: HistoryService
    fields: FieldService
    validation: ValidationService
    cleaning: CleaningService
    matching: MatchingService
    reconciliation: ReconciliationService
    exports: ExportService
    structure: StructureService
    _repo: SqliteWorkspaceRepository
    _jobs: ThreadJobRunner
    shutdown_requested: bool = field(default=False)

    def close(self) -> None:
        self._jobs.shutdown(wait=True)
        self._repo.close()


FAULT_ENV = "DATAGUARD_TEST_CRASH_AT"


def _env_fault_hook(settings: Settings) -> Callable[[str], None] | None:
    """Test mode only (TEST G-prime): ``DATAGUARD_TEST_CRASH_AT=<point>`` kills the process at that
    point of the save protocol, as a power cut would."""
    point = os.environ.get(FAULT_ENV)
    if settings.mode != "test" or not point:
        return None
    if point not in FAULT_POINTS + EXPORT_FAULT_POINTS:
        raise ValueError(f"unknown fault point {point!r}")

    def crash(current: str) -> None:
        if current == point:
            os._exit(137)

    return crash


def build_container(
    settings: Settings,
    auth: SessionAuthority | None = None,
    fault_hook: Callable[[str], None] | None = None,
) -> Container:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    repo = SqliteWorkspaceRepository(settings.data_dir)
    jobs = ThreadJobRunner(repo.workspace_db, repo.opened_ids, max_workers=settings.job_workers)
    service = WorkspaceService(
        repo=repo,
        audit=SqliteAuditReader(repo.workspace_db),
        jobs=jobs,
        integrity=SqliteIntegrityChecker(repo),
    )
    file_repo = SqliteFileRepository(repo.workspace_db, repo.opened_ids)
    ws_files = LocalWorkspaceFiles(repo.workspace_root)
    edit_repo = SqliteEditRepository(repo.workspace_db)
    engine = ExcelEngine()
    files = FileService(
        workspaces=repo,
        repo=file_repo,
        files=ws_files,
        engine=engine,
        jobs=jobs,
        new_id=new_id,
        max_upload_bytes=settings.max_upload_mb * 1024 * 1024,
    )
    hook = fault_hook or _env_fault_hook(settings)
    saves = SaveService(
        workspaces=repo,
        repo=file_repo,
        files=ws_files,
        engine=engine,
        jobs=jobs,
        new_id=new_id,
        fault_hook=hook,
        edits=edit_repo,
    )
    matching_repo = SqliteMatchingRepository(repo.workspace_db)
    recon_repo = SqliteReconciliationRepository(repo.workspace_db)
    operations = OperationService(repo, file_repo, matching_repo, recon_repo)
    quality = SqliteQualityRepository(repo.workspace_db)
    extra = (settings.dev_origin,) if settings.dev_origin else ()
    return Container(
        settings=settings,
        auth=auth or SessionAuthority(),
        policy=OriginPolicy.for_port(settings.port, extra),
        workspaces=service,
        files=files,
        operations=operations,
        saves=saves,
        grid=GridService(file_repo, edit_repo),
        history=HistoryService(edit_repo),
        fields=FieldService(file_repo, quality),
        validation=ValidationService(file_repo, quality, jobs, operations),
        cleaning=CleaningService(file_repo, quality, jobs, operations),
        matching=MatchingService(file_repo, matching_repo, quality, jobs, RapidFuzzEngine()),
        reconciliation=ReconciliationService(file_repo, matching_repo, recon_repo),
        exports=ExportService(
            workspaces=repo,
            files_repo=file_repo,
            exports=SqliteExportRepository(repo.workspace_db),
            files=ws_files,
            writer=ExcelExportWriter(engine),
            out=LocalExportFiles(ws_files),
            settings=SqliteAppSettings(repo.catalog),
            jobs=jobs,
            new_id=new_id,
            now=utc_now_iso,
            data_dir=settings.data_dir,
            default_folder=settings.export_dir,
            fault_hook=hook,
        ),
        structure=StructureService(
            workspaces=repo,
            repo=file_repo,
            structures=SqliteStructureRepository(repo.workspace_db),
            files=ws_files,
            engine=engine,
            writer=ExcelStructureWriter(),
            jobs=jobs,
            new_id=new_id,
        ),
        _repo=repo,
        _jobs=jobs,
    )
