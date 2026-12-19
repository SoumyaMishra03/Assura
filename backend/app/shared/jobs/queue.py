"""Durable SQL-backed job queue.

The prototype intentionally uses a single PostgreSQL table and a single worker
thread rather than Kafka or a managed queue. Tradeoff: work survives process
restarts, but throughput is modest and a crashed job is retried after its lease
expires. This is documented in ``backend/README.md``.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.shared.core.config import Settings
from app.shared.core.time import utcnow
from app.shared.jobs.models import BackgroundJob


class SqlJobQueue:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def enqueue(
        self,
        session: Session,
        job_type: str,
        payload: dict[str, Any],
        *,
        max_attempts: int | None = None,
    ) -> UUID:
        job = BackgroundJob(
            job_type=job_type,
            payload=payload,
            status="pending",
            attempts=0,
            max_attempts=max_attempts or self._settings.job_max_attempts,
            run_after=utcnow(),
        )
        session.add(job)
        session.flush()
        return job.id

    def drain(self) -> None:
        return None

    def claim_next(self, session: Session) -> BackgroundJob | None:
        now = utcnow()
        stale_before = now - timedelta(seconds=self._settings.job_lease_seconds)
        statement = (
            select(BackgroundJob)
            .where(
                or_(
                    and_(
                        BackgroundJob.status == "pending",
                        BackgroundJob.run_after <= now,
                    ),
                    and_(
                        BackgroundJob.status == "running",
                        BackgroundJob.locked_at.is_not(None),
                        BackgroundJob.locked_at < stale_before,
                    ),
                )
            )
            .order_by(BackgroundJob.created_at.asc())
            .limit(1)
        )
        if session.get_bind().dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)

        job = session.scalars(statement).first()
        if job is None:
            return None

        job.status = "running"
        job.locked_at = now
        job.attempts += 1
        session.flush()
        return job

    def complete(self, session: Session, job_id: UUID) -> None:
        job = session.get(BackgroundJob, job_id)
        if job is None:
            return
        job.status = "succeeded"
        job.locked_at = None
        job.last_error = None
        session.flush()

    def fail(self, session: Session, job_id: UUID, error: str, *, retryable: bool) -> None:
        job = session.get(BackgroundJob, job_id)
        if job is None:
            return
        job.locked_at = None
        job.last_error = error[:1000]
        if retryable and job.attempts < job.max_attempts:
            job.status = "pending"
            backoff = self._settings.job_retry_backoff_seconds * job.attempts
            job.run_after = utcnow() + timedelta(seconds=backoff)
        else:
            job.status = "failed"
        session.flush()
