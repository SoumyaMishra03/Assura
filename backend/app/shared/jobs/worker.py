"""Single background worker thread for durable jobs."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from sqlalchemy.orm import Session, sessionmaker

from app.shared.core.config import Settings
from app.shared.core.errors import AppError
from app.shared.jobs.base import JobHandler, PermanentJobError
from app.shared.jobs.queue import SqlJobQueue

logger = logging.getLogger(__name__)


class JobWorker:
    def __init__(
        self,
        *,
        queue: SqlJobQueue,
        session_factory: sessionmaker[Session],
        handlers: dict[str, JobHandler],
        settings: Settings,
        stop_event: threading.Event | None = None,
    ) -> None:
        self._queue = queue
        self._session_factory = session_factory
        self._handlers = handlers
        self._settings = settings
        self._stop = stop_event or threading.Event()
        self._thread = threading.Thread(target=self._run, name="assura-job-worker", daemon=True)

    def start(self) -> None:
        self._thread.start()
        logger.info("job_worker_started")

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=10)
        logger.info("job_worker_stopped")

    def run_once(self) -> bool:
        """Claim and execute at most one job. Returns True if work was found."""
        with self._session_factory() as session:
            job = self._queue.claim_next(session)
            if job is None:
                session.rollback()
                return False
            session.commit()
            job_id = job.id
            job_type = job.job_type
            job_attempt = job.attempts
            payload = dict(job.payload)

        handler: Callable[[dict], None] | None = self._handlers.get(job_type)
        if handler is None:
            logger.error(
                "job_handler_missing",
                extra={"job_type": job_type, "job_id": str(job_id)},
            )
            with self._session_factory() as session:
                self._queue.fail(session, job_id, "handler_missing", retryable=False)
                session.commit()
            return True

        try:
            handler(payload)
        except PermanentJobError as exc:
            logger.warning(
                "job_failed_permanent",
                extra={
                    "job_type": job_type,
                    "job_id": str(job_id),
                    "attempt": job_attempt,
                    "error_type": type(exc).__name__,
                },
            )
            self._finish_failed(job_id, _safe_error_label(exc), retryable=False)
        except Exception as exc:
            retryable = getattr(exc, "retryable", True)
            logger.warning(
                "job_failed_retryable" if retryable else "job_failed_non_retryable",
                extra={
                    "job_type": job_type,
                    "job_id": str(job_id),
                    "attempt": job_attempt,
                    "error_type": type(exc).__name__,
                },
            )
            self._finish_failed(
                job_id,
                _safe_error_label(exc),
                retryable=retryable,
            )
        else:
            with self._session_factory() as session:
                self._queue.complete(session, job_id)
                session.commit()
            logger.info(
                "job_succeeded",
                extra={
                    "job_type": job_type,
                    "job_id": str(job_id),
                    "attempt": job_attempt,
                },
            )
        return True

    def _finish_failed(self, job_id, error: str, *, retryable: bool) -> None:
        with self._session_factory() as session:
            self._queue.fail(session, job_id, error, retryable=retryable)
            session.commit()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                worked = self.run_once()
            except Exception as exc:
                logger.error(
                    "job_worker_iteration_failed",
                    extra={"error_type": type(exc).__name__},
                )
                worked = False
            if not worked:
                self._stop.wait(self._settings.job_poll_interval_seconds)


def _safe_error_label(error: Exception) -> str:
    if isinstance(error, AppError):
        return error.code
    return type(error).__name__
