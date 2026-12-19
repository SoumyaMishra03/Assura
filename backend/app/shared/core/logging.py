"""Structured JSON logging with request IDs and secret redaction.

Policy text, transcripts, uploaded bytes, and provider payloads are never logged.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.shared.core.context import get_request_id

_REDACTED_KEY_PARTS = (
    "apikey",
    "apisubscriptionkey",
    "authorization",
    "password",
    "secret",
    "token",
    "cookie",
    "databaseurl",
)
_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+\S+")
_KEY_VALUE_SECRET_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|api-subscription-key|password|secret|access[_-]?token|"
    r"refresh[_-]?token|database[_-]?url)\s*[:=]\s*[^\s,;]+"
)
_DATABASE_CREDENTIAL_PATTERN = re.compile(r"(?i)(://[^:/\s]+:)[^@/\s]+(@)")
_CONFIGURED_HANDLERS: list[logging.Handler] = []

_RESERVED = {
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "taskName",
    "request_id",
}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _sanitize_text(record.getMessage()),
        }
        request_id = get_request_id()
        if request_id:
            payload["request_id"] = _sanitize_text(request_id)

        for key, value in record.__dict__.items():
            if key in _RESERVED or key.startswith("_"):
                continue
            payload[key] = _sanitize_value(key, value)

        if record.exc_info:
            payload["exception"] = _sanitize_text(self.formatException(record.exc_info))

        return json.dumps(payload, default=str, ensure_ascii=True)


def _is_sensitive_key(key: str) -> bool:
    normalized = key.lower().replace("_", "").replace("-", "")
    return any(part in normalized for part in _REDACTED_KEY_PARTS)


def _sanitize_text(value: str) -> str:
    sanitized = _BEARER_PATTERN.sub("Bearer [redacted]", value)
    sanitized = _KEY_VALUE_SECRET_PATTERN.sub(
        lambda match: f"{match.group(1)}=[redacted]", sanitized
    )
    sanitized = _DATABASE_CREDENTIAL_PATTERN.sub(
        lambda match: f"{match.group(1)}[redacted]{match.group(2)}", sanitized
    )
    if len(sanitized) > 500:
        return sanitized[:500] + "...[truncated]"
    return sanitized


def _sanitize_value(key: str, value: Any) -> Any:
    if _is_sensitive_key(key):
        return "[redacted]"
    if isinstance(value, dict):
        return {
            str(child_key): _sanitize_value(str(child_key), child)
            for child_key, child in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(key, child) for child in value]
    if isinstance(value, str):
        return _sanitize_text(value)
    return value


def configure_logging(
    level: str = "INFO",
    *,
    log_file_path: str | Path = Path("var/logs/assura.jsonl"),
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5,
) -> None:
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive.")
    if backup_count < 0:
        raise ValueError("backup_count must not be negative.")

    root = logging.getLogger()
    root.setLevel(level.upper())

    formatter = JsonFormatter()
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    for handler in _CONFIGURED_HANDLERS:
        root.removeHandler(handler)
        handler.close()
    _CONFIGURED_HANDLERS.clear()

    root.handlers = [console_handler]
    path = Path(log_file_path).expanduser()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            path,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
    except OSError as exc:
        logging.getLogger("assura.logging").critical(
            "file_log_sink_initialization_failed",
            extra={"error_type": type(exc).__name__, "log_file_name": path.name},
        )
        _CONFIGURED_HANDLERS.append(console_handler)
        raise RuntimeError("Required file log sink could not be initialized.") from exc

    file_handler.setFormatter(formatter)
    root.handlers = [console_handler, file_handler]
    _CONFIGURED_HANDLERS.extend((console_handler, file_handler))

    # Keep third-party noise down but leave application logs intact.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
