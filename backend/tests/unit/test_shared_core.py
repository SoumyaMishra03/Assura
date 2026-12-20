"""Shared core tests: settings, dependencies, logging, middleware, storage, errors."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import UUID

import pytest
from app.shared.core.config import Settings
from app.shared.core.context import reset_request_id, set_request_id
from app.shared.core.errors import (
    BadRequestError,
    ForbiddenError,
    StorageError,
    UnsupportedFileTypeError,
    ValidationAppError,
    register_exception_handlers,
)
from app.shared.core.logging import JsonFormatter, configure_logging
from app.shared.core.middleware import RequestContextMiddleware
from app.shared.deps import (
    ensure_rider_scope,
    get_optional_rider_header,
    get_rider_header,
)
from app.shared.providers.fakes import FakeVoiceProvider
from app.shared.storage.base import LocalFileStorage
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.conftest import RIDER_1


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = {
        "environment": "test",
        "storage_root": tmp_path / "storage",
        "sarvam_api_key": None,
        "jobs_enabled": False,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def test_settings_normalise_prefix_and_log_level(tmp_path):
    settings = _settings(tmp_path, api_prefix="api/v2/", log_level="debug")
    assert settings.api_prefix == "/api/v2"
    assert settings.log_level == "DEBUG"
    assert settings.is_test is True

    root_prefix = _settings(tmp_path, api_prefix="/", log_level="info")
    assert root_prefix.api_prefix == ""
    assert root_prefix.is_test is True
    assert root_prefix.sarvam_stt_model == "saaras:v4"
    assert root_prefix.sarvam_tts_model == "bulbul:v3"
    assert root_prefix.sarvam_tts_speaker == "shubh"
    assert root_prefix.sarvam_translation_model == "sarvam-translate:v1"


def test_settings_accept_sarvam_translation_model_environment_override(monkeypatch):
    monkeypatch.setenv("ASSURA_SARVAM_TRANSLATION_MODEL", "sarvam-translate:custom")

    configured = Settings(_env_file=None)

    assert configured.sarvam_translation_model == "sarvam-translate:custom"


def test_settings_accept_documented_log_file_environment_aliases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    log_path = tmp_path / "logs" / "assura.jsonl"
    monkeypatch.setenv("ASSURA_LOG_FILE", str(log_path))
    configured = Settings(_env_file=None)
    assert configured.log_file_path == log_path

    monkeypatch.delenv("ASSURA_LOG_FILE")
    alternate_path = tmp_path / "alternate.jsonl"
    monkeypatch.setenv("ASSURA_LOG_FILE_PATH", str(alternate_path))
    configured = Settings(_env_file=None)
    assert configured.log_file_path == alternate_path


@pytest.mark.parametrize(
    "overrides",
    [
        {"environment": "staging"},
        {"max_upload_bytes": 0},
        {"ocr_min_confidence": 1.01},
        {"sarvam_min_confidence": -0.01},
        {"min_native_text_chars": 0},
        {"pdf_render_dpi": 50},
        {"llm_max_retries": 10},
        {"ollama_max_retries": 10},
        {"job_lease_seconds": 5},
        {"max_clauses_per_page": 0},
    ],
)
def test_settings_reject_out_of_range_values(tmp_path, overrides):
    with pytest.raises(ValidationError):
        _settings(tmp_path, **overrides)


def test_cloud_llm_fallback_is_restricted_to_local_demo_mode(tmp_path):
    local_settings = _settings(
        tmp_path,
        environment="local",
        llm_cloud_fallback_enabled=True,
    )
    assert local_settings.llm_cloud_fallback_enabled is True

    with pytest.raises(ValidationError):
        _settings(
            tmp_path,
            environment="test",
            llm_cloud_fallback_enabled=True,
        )


def test_local_voice_extraction_client_is_ollama_only(settings):
    from app.shared.factory import _build_local_llm_client
    from app.shared.providers.chat_completions import OpenAICompatibleChatProvider

    local_client = _build_local_llm_client(
        settings.model_copy(update={"llm_cloud_fallback_enabled": True})
    )

    assert isinstance(local_client, OpenAICompatibleChatProvider)
    assert local_client.provider == "ollama"
    assert local_client.model == "qwen2.5:3b"
    assert local_client._max_retries == 0


def test_local_llm_factory_keeps_ollama_retries_separate(settings):
    from app.shared.factory import _build_llm_client

    client = _build_llm_client(
        settings.model_copy(update={"llm_max_retries": 2, "ollama_max_retries": 0})
    )
    local, groq, openai = client._providers

    assert local.provider == "ollama"
    assert local._max_retries == 0
    assert groq._max_retries == 2
    assert openai._max_retries == 2
    assert client._cloud_fallback_enabled is False


def test_settings_default_local_model_and_retries(tmp_path):
    settings = _settings(tmp_path)

    assert settings.ollama_model == "qwen2.5:3b"
    assert settings.ollama_max_retries == 0
    assert settings.llm_timeout_seconds == 45
    assert settings.llm_max_retries == 1


def test_settings_accept_local_model_and_retry_overrides(monkeypatch):
    monkeypatch.setenv("ASSURA_OLLAMA_MODEL", "qwen2.5:7b")
    monkeypatch.setenv("ASSURA_OLLAMA_MAX_RETRIES", "1")

    settings = Settings(_env_file=None)

    assert settings.ollama_model == "qwen2.5:7b"
    assert settings.ollama_max_retries == 1


def test_rider_header_dependencies_validate_uuids():
    assert get_rider_header(x_rider_id=f"  {RIDER_1}  ") == RIDER_1
    assert get_optional_rider_header(x_rider_id=None) is None
    assert get_optional_rider_header(x_rider_id=str(RIDER_1)) == RIDER_1

    with pytest.raises(BadRequestError) as exc_info:
        get_rider_header(x_rider_id=None)
    assert exc_info.value.code == "rider_id_required"
    assert exc_info.value.status_code == 400

    with pytest.raises(ValidationAppError) as blank_exc:
        get_rider_header(x_rider_id="   ")
    assert blank_exc.value.code == "invalid_rider_id"

    with pytest.raises(ValidationAppError) as exc_info:
        get_rider_header(x_rider_id="not-a-uuid")
    assert exc_info.value.code == "invalid_rider_id"
    assert exc_info.value.status_code == 422

    with pytest.raises(ValidationAppError):
        get_optional_rider_header(x_rider_id="not-a-uuid")

    ensure_rider_scope(RIDER_1, RIDER_1)
    with pytest.raises(ForbiddenError) as scope_exc:
        ensure_rider_scope(RIDER_1, UUID("10000000-0000-4000-8000-000000000002"))
    assert scope_exc.value.code == "rider_scope_mismatch"
    assert scope_exc.value.status_code == 403


def test_json_formatter_redacts_secrets_truncates_long_values_and_adds_request_id():
    set_request_id("req-log-1")
    try:
        record = logging.LogRecord(
            "assura.test", logging.INFO, __file__, 1, "message with context", (), None
        )
        record.api_key = "super-secret-value"
        record.Authorization = "Bearer should-not-leak"
        record.note = "x" * 600
        record._private = "hidden"
        rendered = JsonFormatter().format(record)
        payload = json.loads(rendered)
    finally:
        reset_request_id()

    assert payload["request_id"] == "req-log-1"
    assert payload["message"] == "message with context"
    assert payload["api_key"] == "[redacted]"
    assert payload["Authorization"] == "[redacted]"
    assert payload["note"].endswith("...[truncated]")
    assert len(payload["note"]) == 500 + len("...[truncated]")
    assert "_private" not in payload
    assert "super-secret-value" not in rendered
    assert "should-not-leak" not in rendered


def test_json_formatter_includes_exception_text():
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        import sys

        record = logging.LogRecord(
            "assura.test",
            logging.ERROR,
            __file__,
            1,
            "failed",
            (),
            exc_info=sys.exc_info(),
        )
    payload = json.loads(JsonFormatter().format(record))
    assert "RuntimeError: boom" in payload["exception"]


def test_configure_logging_is_idempotent_and_installs_json_handlers(tmp_path: Path):
    log_path = tmp_path / "logs" / "assura.jsonl"
    configure_logging("warning", log_file_path=log_path)
    configure_logging("INFO", log_file_path=log_path)
    root = logging.getLogger()
    assert root.level == logging.INFO
    assert len(root.handlers) == 2
    assert all(isinstance(handler.formatter, JsonFormatter) for handler in root.handlers)
    assert {type(handler).__name__ for handler in root.handlers} == {
        "StreamHandler",
        "RotatingFileHandler",
    }
    assert logging.getLogger("httpx").level == logging.WARNING


def test_configure_logging_writes_same_json_event_to_stdout_and_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    log_path = tmp_path / "logs" / "assura.jsonl"
    configure_logging("INFO", log_file_path=log_path)

    logging.getLogger("assura.claims").info(
        "claim_logged",
        extra={"claim_id": "claim-demo-1", "event": "claim_logged"},
    )

    console_line = capsys.readouterr().out.strip().splitlines()[-1]
    console_payload = json.loads(console_line)
    file_payload = json.loads(log_path.read_text(encoding="utf-8").strip())
    assert console_payload["event"] == file_payload["event"] == "claim_logged"
    assert console_payload["claim_id"] == file_payload["claim_id"] == "claim-demo-1"


def test_configure_logging_rotates_file(tmp_path: Path):
    log_path = tmp_path / "logs" / "assura.jsonl"
    configure_logging(
        "INFO",
        log_file_path=log_path,
        max_bytes=300,
        backup_count=2,
    )
    logger = logging.getLogger("assura.claims.rotation")

    for index in range(5):
        logger.info("claim_event", extra={"event_number": index, "detail": "x" * 120})

    assert log_path.exists()
    assert log_path.with_name("assura.jsonl.1").exists()


def test_json_formatter_redacts_nested_sensitive_fields():
    record = logging.LogRecord("assura.test", logging.INFO, __file__, 1, "safe event", (), None)
    record.metadata = {
        "access_token": "nested-secret",
        "claim_id": "claim-demo-2",
        "details": {"database_url": "postgresql://user:password@host/db"},
    }

    rendered = JsonFormatter().format(record)
    payload = json.loads(rendered)

    assert payload["metadata"]["access_token"] == "[redacted]"
    assert payload["metadata"]["details"]["database_url"] == "[redacted]"
    assert payload["metadata"]["claim_id"] == "claim-demo-2"
    assert "nested-secret" not in rendered
    assert "postgresql://" not in rendered


def test_json_formatter_redacts_secrets_from_messages():
    record = logging.LogRecord(
        "assura.test",
        logging.ERROR,
        __file__,
        1,
        "request failed: Bearer abc123 password=hunter2",
        (),
        None,
    )

    rendered = JsonFormatter().format(record)

    assert "abc123" not in rendered
    assert "hunter2" not in rendered


def test_request_id_middleware_echoes_and_errors_use_same_request_id(client):
    ok = client.get("/health/live", headers={"X-Request-Id": "custom-req-1"})
    assert ok.status_code == 200
    assert ok.headers["x-request-id"] == "custom-req-1"

    error = client.get("/api/v1/riders/10000000-0000-4000-8000-000000000001/policies")
    generated_id = error.headers["x-request-id"]
    assert generated_id
    assert error.json()["error"]["request_id"] == generated_id

    error_with_header = client.get(
        "/api/v1/riders/10000000-0000-4000-8000-000000000001/policies",
        headers={"X-Request-Id": "custom-req-2"},
    )
    assert error_with_header.headers["x-request-id"] == "custom-req-2"
    assert error_with_header.json()["error"]["request_id"] == "custom-req-2"

    missing_route = client.get("/definitely-not-a-route", headers={"X-Request-Id": "nf-1"})
    assert missing_route.status_code == 404
    assert missing_route.json()["error"]["code"] == "not_found"
    assert missing_route.json()["error"]["request_id"] == "nf-1"

    unsafe_header = client.get(
        "/health/live",
        headers={"X-Request-Id": "private transcript"},
    )
    assert unsafe_header.headers["x-request-id"] != "private transcript"
    UUID(unsafe_header.headers["x-request-id"])


def test_validation_errors_never_echo_submitted_values(client):
    response = client.post(
        "/api/v1/recommendations",
        headers={
            "X-Rider-Id": str(RIDER_1),
            "Content-Type": "application/json",
        },
        content=b'{"limit": 999, "secret_payload": "do-not-echo"}',
    )
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "validation_error"
    assert body["request_id"]
    assert isinstance(body["details"]["errors"], list)
    assert body["details"]["errors"][0]["loc"]
    assert "do-not-echo" not in response.text

    malformed = client.post(
        "/api/v1/recommendations",
        headers={
            "X-Rider-Id": str(RIDER_1),
            "Content-Type": "application/json",
        },
        content=b"{not-json-payload",
    )
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "validation_error"
    assert "not-json-payload" not in malformed.text


def test_unhandled_exception_returns_safe_envelope():
    mini = FastAPI()
    mini.add_middleware(RequestContextMiddleware)
    register_exception_handlers(mini)

    @mini.get("/boom")
    def boom() -> None:
        raise RuntimeError("SECRET-STACK-DETAILS")

    with TestClient(mini, raise_server_exceptions=False) as client:
        response = client.get("/boom", headers={"X-Request-Id": "boom-req"})

    assert response.status_code == 500
    body = response.json()["error"]
    assert body["code"] == "internal_error"
    assert body["message"] == "An unexpected error occurred."
    assert body["request_id"] == "boom-req"
    assert response.headers["x-request-id"] == "boom-req"
    assert "SECRET-STACK-DETAILS" not in response.text


def test_readiness_reports_degraded_components(app):
    class FailingStorage:
        def healthcheck(self) -> None:
            raise StorageError("storage down", code="storage_unavailable")

    class FailingSession:
        def execute(self, *_args, **_kwargs) -> None:
            raise RuntimeError("database down")

        def close(self) -> None:
            return None

    original_storage = app.state.storage
    original_factory = app.state.session_factory
    try:
        with TestClient(app) as client:
            app.state.storage = FailingStorage()
            storage_down = client.get("/health/ready")
            assert storage_down.status_code == 503
            assert storage_down.json()["status"] == "degraded"
            assert storage_down.json()["components"] == {
                "database": "ok",
                "storage": "unavailable",
            }

            app.state.storage = original_storage
            app.state.session_factory = lambda: FailingSession()
            db_down = client.get("/health/ready")
            assert db_down.status_code == 503
            assert db_down.json()["components"] == {
                "database": "unavailable",
                "storage": "ok",
            }
    finally:
        app.state.storage = original_storage
        app.state.session_factory = original_factory


def test_cors_allows_configured_frontend_and_idempotency_header(
    settings,
    session_factory,
    memory_storage,
    stub_extractor,
    fake_llm,
):
    from app.shared.factory import create_app

    frontend_origins = ["http://localhost:5173", "http://localhost:5174"]
    cors_settings = settings.model_copy(update={"cors_origins": frontend_origins})
    cors_app = create_app(
        cors_settings,
        session_factory=session_factory,
        storage=memory_storage,
        extractor=stub_extractor,
        llm_client=fake_llm,
        voice_provider=FakeVoiceProvider(),
        inline_jobs=True,
        run_worker=False,
    )

    with TestClient(cors_app) as cors_client:
        for frontend_origin in frontend_origins:
            preflight = cors_client.options(
                "/api/v1/claims/intake",
                headers={
                    "Origin": frontend_origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": ("content-type,idempotency-key,x-rider-id"),
                },
            )
            assert preflight.status_code == 200
            assert preflight.headers["access-control-allow-origin"] == frontend_origin
            allowed_headers = preflight.headers["access-control-allow-headers"].lower()
            assert "idempotency-key" in allowed_headers
            assert "x-rider-id" in allowed_headers

        blocked_origin = cors_client.options(
            "/api/v1/claims/intake",
            headers={
                "Origin": "https://untrusted.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "idempotency-key",
            },
        )
        assert blocked_origin.status_code == 400


def test_local_storage_roundtrip_overwrite_and_delete(tmp_path):
    storage = LocalFileStorage(tmp_path / "root")
    storage.healthcheck()
    assert storage.exists("policies/rider/doc.pdf") is False

    storage.save("policies/rider/doc.pdf", b"first")
    assert storage.exists("policies/rider/doc.pdf") is True
    assert storage.read("policies/rider/doc.pdf") == b"first"

    with pytest.raises(StorageError) as conflict:
        storage.save("policies/rider/doc.pdf", b"second")
    assert conflict.value.code == "storage_conflict"

    storage.save("policies/rider/doc.pdf", b"second", overwrite=True)
    assert storage.read("policies/rider/doc.pdf") == b"second"

    storage.delete("policies/rider/doc.pdf")
    assert storage.exists("policies/rider/doc.pdf") is False
    storage.delete("policies/rider/doc.pdf")

    with pytest.raises(StorageError) as missing:
        storage.read("policies/rider/doc.pdf")
    assert missing.value.code == "storage_not_found"


@pytest.mark.parametrize(
    "key",
    ["", "../escape.txt", "a/../../escape.txt", "/absolute.txt", "\\absolute.txt", "C:/x.txt"],
)
def test_local_storage_rejects_escaping_or_invalid_keys(tmp_path, key):
    storage = LocalFileStorage(tmp_path / "root")
    with pytest.raises(StorageError) as exc_info:
        storage.save(key, b"data")
    assert exc_info.value.code == "invalid_storage_key"


def test_local_storage_wraps_os_errors(tmp_path):
    root = tmp_path / "root"
    storage = LocalFileStorage(root)
    (root / "blocker").write_bytes(b"file")
    with pytest.raises(StorageError) as write_error:
        storage.save("blocker/child.bin", b"data")
    assert write_error.value.code == "storage_write_failed"


def test_exception_types_have_expected_status_and_retryability():
    error = UnsupportedFileTypeError("bad")
    assert error.status_code == 422
    assert error.code == "unsupported_file_type"
    assert error.retryable is False
    custom = ValidationAppError("custom", code="custom_code", status_code=409, retryable=True)
    assert custom.code == "custom_code"
    assert custom.status_code == 409
    assert custom.retryable is True
