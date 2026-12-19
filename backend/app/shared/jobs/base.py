"""Background job interfaces and the in-process test queue."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class PermanentJobError(Exception):
    """Raised when retrying a job cannot help (for example a corrupt file)."""


JobHandler = Callable[[dict[str, Any]], None]


class JobQueue(Protocol):
    """Queue abstraction used by request handlers."""

    def enqueue(
        self,
        session: Session,
        job_type: str,
        payload: dict[str, Any],
        *,
        max_attempts: int | None = None,
    ) -> UUID: ...

    def drain(self) -> None:
        """Run immediately-queued work (no-op for the durable queue)."""


class InlineJobQueue:
    """Deterministic queue used in unit/API tests.

    Jobs are recorded while the request transaction is open and executed by
    ``drain`` after the caller commits. Handler failures are captured (like the
    background worker) so the HTTP response reflects the persisted document
    status instead of propagating background errors into the request.
    """

    def __init__(self, handlers: dict[str, JobHandler]) -> None:
        self._handlers = handlers
        self._pending: list[tuple[str, dict[str, Any]]] = []
        self.failures: list[tuple[str, str]] = []

    def enqueue(
        self,
        session: Session,
        job_type: str,
        payload: dict[str, Any],
        *,
        max_attempts: int | None = None,
    ) -> UUID:
        if job_type not in self._handlers:
            raise ValueError(f"No handler registered for job type {job_type!r}")
        self._pending.append((job_type, dict(payload)))
        return UUID(int=0)

    def drain(self) -> None:
        pending, self._pending = self._pending, []
        for job_type, payload in pending:
            try:
                self._handlers[job_type](payload)
            except Exception as exc:
                logger.warning(
                    "inline_job_failed",
                    extra={"job_type": job_type, "error_type": type(exc).__name__},
                )
                self.failures.append((job_type, type(exc).__name__))
