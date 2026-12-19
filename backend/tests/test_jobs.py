"""Durable job queue and worker retry/lease behaviour."""

from __future__ import annotations

from datetime import timedelta

from app.core.time import utcnow
from app.jobs.base import PermanentJobError
from app.jobs.models import BackgroundJob
from app.jobs.queue import SqlJobQueue
from app.jobs.worker import JobWorker


def _queue(settings):
    return SqlJobQueue(settings.model_copy(update={"job_max_attempts": 2}))


def test_enqueue_claim_complete(settings, session):
    queue = _queue(settings)
    job_id = queue.enqueue(session, "demo", {"x": 1})
    session.commit()

    claimed = queue.claim_next(session)
    assert claimed is not None
    assert claimed.id == job_id
    assert claimed.status == "running"
    assert claimed.attempts == 1
    session.commit()

    queue.complete(session, job_id)
    session.commit()
    assert session.get(BackgroundJob, job_id).status == "succeeded"


def test_retryable_failure_reschedules_until_max_attempts(settings, session):
    settings = settings.model_copy(update={"job_retry_backoff_seconds": 0})
    queue = SqlJobQueue(settings)
    job_id = queue.enqueue(session, "demo", {}, max_attempts=2)
    session.commit()

    claimed = queue.claim_next(session)
    assert claimed is not None
    queue.fail(session, job_id, "transient", retryable=True)
    session.commit()
    job = session.get(BackgroundJob, job_id)
    assert job.status == "pending"
    assert job.last_error == "transient"

    claimed = queue.claim_next(session)
    assert claimed is not None
    assert claimed.attempts == 2
    queue.fail(session, job_id, "still failing", retryable=True)
    session.commit()
    assert session.get(BackgroundJob, job_id).status == "failed"


def test_permanent_failure_does_not_retry(settings, session):
    queue = _queue(settings)
    job_id = queue.enqueue(session, "demo", {})
    session.commit()
    queue.claim_next(session)
    queue.fail(session, job_id, "permanent", retryable=False)
    session.commit()
    assert session.get(BackgroundJob, job_id).status == "failed"


def test_stale_running_job_is_reclaimed_after_lease_expiry(settings, session):
    settings = settings.model_copy(update={"job_lease_seconds": 10})
    queue = SqlJobQueue(settings)
    job_id = queue.enqueue(session, "demo", {})
    session.commit()

    job = queue.claim_next(session)
    assert job is not None
    job.locked_at = utcnow() - timedelta(seconds=60)
    session.commit()

    reclaim = queue.claim_next(session)
    assert reclaim is not None
    assert reclaim.id == job_id
    assert reclaim.attempts == 2


def test_worker_runs_handler_and_records_outcomes(settings, session_factory):
    settings = settings.model_copy(update={"job_retry_backoff_seconds": 0})
    queue = SqlJobQueue(settings)
    with session_factory() as session:
        ok_id = queue.enqueue(session, "ok", {"value": 1})
        bad_id = queue.enqueue(session, "permanent", {}, max_attempts=3)
        session.commit()

    finished_with: list[int] = []
    handlers = {
        "ok": lambda payload: finished_with.append(payload["value"]),
        "permanent": lambda payload: (_ for _ in ()).throw(PermanentJobError("stop")),
    }
    worker = JobWorker(
        queue=queue,
        session_factory=session_factory,
        handlers=handlers,
        settings=settings,
    )
    assert worker.run_once() is True
    assert worker.run_once() is True
    assert worker.run_once() is False
    assert finished_with == [1]

    with session_factory() as session:
        assert session.get(BackgroundJob, ok_id).status == "succeeded"
        assert session.get(BackgroundJob, bad_id).status == "failed"
