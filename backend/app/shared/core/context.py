"""Request-scoped context values (request ID) used by logs and error envelopes."""

from __future__ import annotations

from contextvars import ContextVar

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def set_request_id(value: str) -> None:
    _request_id.set(value)


def get_request_id() -> str | None:
    return _request_id.get()


def reset_request_id() -> None:
    _request_id.set(None)
