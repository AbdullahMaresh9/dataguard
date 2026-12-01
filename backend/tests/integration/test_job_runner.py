"""Job runner (ADR-015): persistence, failure as Problem, cooperative cancellation."""

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.domain.entities.job import Job, JobStatus
from app.domain.errors import JobCancelledError, JobNotCancellableError, NotFoundError, ValidationFailedError
from app.domain.interfaces.ports import JobContext
from app.infrastructure.database.workspace_store import SqliteWorkspaceRepository
from app.workers.job_runner import ThreadJobRunner


@pytest.fixture
def env(tmp_path: Path) -> Iterator[tuple[ThreadJobRunner, str]]:
    repo = SqliteWorkspaceRepository(tmp_path / "data")
    ws = repo.create("A")
    runner = ThreadJobRunner(repo.workspace_db, repo.opened_ids, max_workers=2)
    yield runner, ws.id
    runner.shutdown()
    repo.close()


def _wait(runner: ThreadJobRunner, ws_id: str, job_id: str, timeout: float = 5.0) -> Job:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = runner.get(ws_id, job_id)
        if job.status.is_terminal:
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_success_persists_result(env: tuple[ThreadJobRunner, str]) -> None:
    runner, ws_id = env

    def fn(ctx: JobContext) -> dict[str, object]:
        ctx.report(0.5, "half")
        return {"answer": 42}

    job = runner.submit(ws_id, "test", fn, cancellable=False)
    assert job.status is JobStatus.QUEUED
    done = _wait(runner, ws_id, job.id)
    assert done.status is JobStatus.SUCCEEDED and done.result == {"answer": 42} and done.progress == 1.0
    assert done.started_at and done.finished_at
    assert runner.locate(job.id) == ws_id


def test_failure_stored_as_problem(env: tuple[ThreadJobRunner, str]) -> None:
    runner, ws_id = env

    def domain_fail(_ctx: JobContext) -> dict[str, object]:
        raise ValidationFailedError("bad", {"field": "x"})

    def crash(_ctx: JobContext) -> dict[str, object]:
        raise RuntimeError("secret cell value 12345")

    a = _wait(runner, ws_id, runner.submit(ws_id, "t", domain_fail, cancellable=False).id)
    assert a.status is JobStatus.FAILED and a.error is not None and a.error["code"] == "VALIDATION_ERROR"
    b = _wait(runner, ws_id, runner.submit(ws_id, "t", crash, cancellable=False).id)
    assert b.error == {"code": "INTERNAL_ERROR", "messageKey": "errors.internal", "params": {}}


def test_cooperative_cancel(env: tuple[ThreadJobRunner, str]) -> None:
    runner, ws_id = env
    started = threading.Event()

    def long(ctx: JobContext) -> dict[str, object]:
        started.set()
        for _ in range(500):
            ctx.raise_if_cancelled()
            time.sleep(0.01)
        return {}

    job = runner.submit(ws_id, "t", long, cancellable=True)
    assert started.wait(5)
    assert runner.request_cancel(ws_id, job.id).status in (JobStatus.CANCELLING, JobStatus.CANCELLED)
    assert _wait(runner, ws_id, job.id).status is JobStatus.CANCELLED
    with pytest.raises(JobNotCancellableError):
        runner.request_cancel(ws_id, job.id)


def test_non_cancellable_job_rejects_cancel(env: tuple[ThreadJobRunner, str]) -> None:
    runner, ws_id = env
    gate = threading.Event()

    def blocked(_ctx: JobContext) -> dict[str, object]:
        gate.wait(5)
        return {}

    job = runner.submit(ws_id, "t", blocked, cancellable=False)
    with pytest.raises(JobNotCancellableError):
        runner.request_cancel(ws_id, job.id)
    gate.set()
    assert _wait(runner, ws_id, job.id).status is JobStatus.SUCCEEDED


def test_unknown_job(env: tuple[ThreadJobRunner, str]) -> None:
    runner, _ws = env
    with pytest.raises(NotFoundError):
        runner.locate("01UNKNOWN")


def test_cancelled_error_is_not_a_domain_failure() -> None:
    assert not issubclass(JobCancelledError, ValidationFailedError)
