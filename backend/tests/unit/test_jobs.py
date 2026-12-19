"""Durable job queue and worker retry/lease behaviour."""

from __future__ import annotations

from datetime import timedelta

import pytest
from app.shared.core.errors import ProviderMalformedOutputError
from app.shared.core.time import utcnow
from app.shared.jobs.base import PermanentJobError
from app.shared.jobs.models import BackgroundJob
from app.shared.jobs.queue import SqlJobQueue
from app.shared.jobs.worker import JobWorker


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


def test_job_is_not_claimed_before_run_after_and_retry_uses_backoff(settings, session):
    settings = settings.model_copy(update={"job_retry_backoff_seconds": 30})
    queue = SqlJobQueue(settings)
    job_id = queue.enqueue(session, "demo", {}, max_attempts=2)
    session.commit()

    job = session.get(BackgroundJob, job_id)
    job.run_after = utcnow() + timedelta(minutes=5)
    session.commit()
    assert queue.claim_next(session) is None

    job.run_after = utcnow() - timedelta(seconds=1)
    session.commit()
    claimed = queue.claim_next(session)
    assert claimed is not None
    assert claimed.attempts == 1
    queue.fail(session, job_id, "transient", retryable=True)
    session.commit()

    job = session.get(BackgroundJob, job_id)
    assert job.status == "pending"
    assert job.locked_at is None
    assert job.run_after > utcnow() + timedelta(seconds=15)
    assert queue.claim_next(session) is None

    job.run_after = utcnow() - timedelta(seconds=1)
    session.commit()
    reclaimed = queue.claim_next(session)
    assert reclaimed is not None
    assert reclaimed.id == job_id
    assert reclaimed.attempts == 2


def test_retryable_failure_at_max_attempts_one_is_permanent(settings, session):
    queue = SqlJobQueue(settings)
    job_id = queue.enqueue(session, "demo", {}, max_attempts=1)
    session.commit()
    assert queue.claim_next(session) is not None
    queue.fail(session, job_id, "failed once", retryable=True)
    session.commit()
    job = session.get(BackgroundJob, job_id)
    assert job.status == "failed"
    assert job.attempts == 1


def test_complete_and_fail_unknown_job_ids_are_noops(settings, session):
    queue = SqlJobQueue(settings)
    missing_id = __import__("uuid").uuid4()
    queue.complete(session, missing_id)
    queue.fail(session, missing_id, "ignored", retryable=True)
    session.commit()
    assert session.get(BackgroundJob, missing_id) is None


def test_worker_retries_transient_handler_failure_then_succeeds(settings, session_factory):
    settings = settings.model_copy(update={"job_retry_backoff_seconds": 0})
    queue = SqlJobQueue(settings)
    with session_factory() as session:
        job_id = queue.enqueue(session, "flaky", {}, max_attempts=3)
        session.commit()

    calls = {"count": 0}

    def flaky(_payload):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("temporary failure")

    worker = JobWorker(
        queue=queue,
        session_factory=session_factory,
        handlers={"flaky": flaky},
        settings=settings,
    )
    assert worker.run_once() is True
    with session_factory() as session:
        job = session.get(BackgroundJob, job_id)
        assert job.status == "pending"
        assert job.attempts == 1
        assert job.last_error == "RuntimeError"

    assert worker.run_once() is True
    with session_factory() as session:
        job = session.get(BackgroundJob, job_id)
        assert job.status == "succeeded"
        assert job.attempts == 2
        assert job.last_error is None
    assert worker.run_once() is False
    assert calls["count"] == 2


def test_worker_does_not_retry_malformed_provider_output(settings, session_factory):
    queue = SqlJobQueue(settings)
    with session_factory() as session:
        job_id = queue.enqueue(session, "malformed", {})
        session.commit()

    worker = JobWorker(
        queue=queue,
        session_factory=session_factory,
        handlers={
            "malformed": lambda _payload: (_ for _ in ()).throw(
                ProviderMalformedOutputError("untrusted output")
            )
        },
        settings=settings,
    )

    assert worker.run_once() is True
    with session_factory() as session:
        job = session.get(BackgroundJob, job_id)
        assert job.status == "failed"
        assert job.attempts == 1
        assert job.last_error == "provider_malformed_output"


def test_worker_missing_handler_marks_job_permanently_failed(settings, session_factory):
    queue = SqlJobQueue(settings)
    with session_factory() as session:
        job_id = queue.enqueue(session, "unknown", {})
        session.commit()
    worker = JobWorker(
        queue=queue,
        session_factory=session_factory,
        handlers={},
        settings=settings,
    )
    assert worker.run_once() is True
    with session_factory() as session:
        job = session.get(BackgroundJob, job_id)
        assert job.status == "failed"
        assert job.last_error == "handler_missing"


def test_inline_job_queue_records_failures_and_clears_pending(settings, session):
    from app.shared.jobs.base import InlineJobQueue

    seen: list[int] = []
    queue = InlineJobQueue(
        {
            "ok": lambda payload: seen.append(payload["value"]),
            "bad": lambda payload: (_ for _ in ()).throw(RuntimeError("boom")),
        }
    )
    with pytest.raises(ValueError):
        queue.enqueue(session, "missing-handler", {})

    queue.enqueue(session, "ok", {"value": 1})
    queue.enqueue(session, "bad", {})
    queue.drain()
    queue.drain()
    assert seen == [1]
    assert queue.failures == [("bad", "RuntimeError")]


def test_inline_job_queue_accepts_multiple_sequential_drains(session):
    from app.shared.jobs.base import InlineJobQueue

    seen: list[int] = []
    queue = InlineJobQueue({"ok": lambda payload: seen.append(payload["value"])})
    queue.enqueue(session, "ok", {"value": 1})
    queue.drain()
    queue.enqueue(session, "ok", {"value": 2})
    queue.drain()
    assert seen == [1, 2]
    assert queue.failures == []
