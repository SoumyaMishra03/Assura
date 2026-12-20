"""Provider adapter tests with mock HTTP transports (no live credentials)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
from app.shared.core.errors import (
    ProviderError,
    ProviderMalformedOutputError,
    ProviderTimeoutError,
    ValidationAppError,
)
from app.shared.factory import _build_llm_client
from app.shared.providers.chat_completions import OpenAICompatibleChatProvider
from app.shared.providers.fallback import FallbackStructuredLLMClient
from app.shared.providers.sarvam import SarvamVoiceProvider
from app.shared.providers.structured_llm import StructuredLLMResult
from pydantic import BaseModel, SecretStr


class Answer(BaseModel):
    value: str


def _chat_response(content: str, status: int = 200, **headers: str) -> httpx.Response:
    return httpx.Response(
        status,
        headers=headers,
        json={"choices": [{"message": {"content": content}}]},
    )


def _llm_provider(
    settings,
    handler,
    *,
    provider: str = "groq",
    model: str | None = "test-model",
    api_key: str | None = "test-key-not-a-secret",
    retries: int = 1,
    sleeps: list[float] | None = None,
) -> tuple[OpenAICompatibleChatProvider, list[float]]:
    sleep_calls = sleeps if sleeps is not None else []
    base_url = {
        "ollama": "http://localhost:11434/v1",
        "groq": "https://api.groq.com/openai/v1",
        "openai": "https://api.openai.com/v1",
    }[provider]
    client = OpenAICompatibleChatProvider(
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=SecretStr(api_key) if api_key else None,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=retries,
        retry_max_delay_seconds=settings.llm_retry_max_delay_seconds,
        transport=httpx.MockTransport(handler),
        sleep=sleep_calls.append,
    )
    return client, sleep_calls


def test_ollama_uses_local_chat_endpoint_without_auth(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "http://localhost:11434/v1/chat/completions"
        assert "Authorization" not in request.headers
        body = json.loads(request.content)
        assert body["model"] == "local-model"
        assert body["response_format"] == {
            "type": "json_schema",
            "json_schema": {
                "name": "Answer",
                "schema": Answer.model_json_schema(),
            },
        }
        return _chat_response('{"value": "local"}')

    client, _ = _llm_provider(
        settings, handler, provider="ollama", model="local-model", api_key=None
    )
    result = client.generate_structured("task", "instructions", {"x": 1}, Answer)
    assert result.value.value == "local"
    assert result.provider == "ollama"
    assert result.model == "local-model"


@pytest.mark.parametrize(
    ("provider", "base_url"),
    [
        ("groq", "https://api.groq.com/openai/v1"),
        ("openai", "https://api.openai.com/v1"),
    ],
)
def test_hosted_chat_endpoint_uses_bearer_auth_without_extra_provider_headers(
    settings, provider, base_url
):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == f"{base_url}/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key-not-a-secret"
        assert "HTTP-Referer" not in request.headers
        assert "X-Title" not in request.headers
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        assert body["response_format"] == {"type": "json_object"}
        return _chat_response('{"value": "hosted"}')

    client, _ = _llm_provider(settings, handler, provider=provider)
    result = client.generate_structured("task", "instructions", {}, Answer)
    assert result.value.value == "hosted"
    assert result.provider == provider


def test_missing_model_or_hosted_key_is_skipped_by_router(settings):
    local = OpenAICompatibleChatProvider(
        provider="ollama",
        base_url="http://localhost:11434/v1",
        model=None,
        api_key=None,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=0,
        retry_max_delay_seconds=settings.llm_retry_max_delay_seconds,
    )
    hosted = OpenAICompatibleChatProvider(
        provider="groq",
        base_url="https://api.groq.com/openai/v1",
        model="hosted-model",
        api_key=None,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=0,
        retry_max_delay_seconds=settings.llm_retry_max_delay_seconds,
    )
    router = FallbackStructuredLLMClient(
        [local, hosted],
        cloud_fallback_enabled=True,
    )
    with pytest.raises(ProviderError) as exc_info:
        router.generate_structured("task", "instructions", {}, Answer)
    assert exc_info.value.code == "llm_not_configured"


def test_retryable_status_uses_bounded_retry_after(settings):
    calls = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return _chat_response("", 429, **{"Retry-After": "8"})
        return _chat_response('{"value": "recovered"}')

    client, _ = _llm_provider(settings, handler, retries=1, sleeps=sleeps)
    result = client.generate_structured("task", "instructions", {}, Answer)
    assert result.value.value == "recovered"
    assert calls["count"] == 2
    assert sleeps == [settings.llm_retry_max_delay_seconds]


def test_code_fenced_json_output_parses(settings):
    client, _ = _llm_provider(
        settings,
        lambda request: _chat_response('```json\n{"value": "fenced"}\n```'),
        retries=0,
    )

    result = client.generate_structured("task", "instructions", {}, Answer)

    assert result.value.value == "fenced"


def test_retry_after_http_date_is_bounded(settings):
    calls = {"count": 0}
    sleeps: list[float] = []
    retry_after = format_datetime(datetime.now(UTC) + timedelta(seconds=30))

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return _chat_response("", 429, **{"Retry-After": retry_after})
        return _chat_response('{"value": "recovered"}')

    client, _ = _llm_provider(settings, handler, retries=1, sleeps=sleeps)
    result = client.generate_structured("task", "instructions", {}, Answer)

    assert result.value.value == "recovered"
    assert sleeps == [settings.llm_retry_max_delay_seconds]


def test_retryable_status_exhausts_bounded_retries(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503)

    client, _ = _llm_provider(settings, handler, retries=1)
    with pytest.raises(ProviderError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert calls["count"] == 2
    assert exc_info.value.retryable is True


def test_timeout_is_typed_and_retryable(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client, _ = _llm_provider(settings, handler, retries=0)
    with pytest.raises(ProviderTimeoutError):
        client.generate_structured("task", "instructions", {}, Answer)


def test_ollama_timeout_uses_one_attempt_by_default(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ReadTimeout("timed out", request=request)

    client, sleeps = _llm_provider(
        settings,
        handler,
        provider="ollama",
        model=settings.ollama_model,
        api_key=None,
        retries=settings.ollama_max_retries,
    )
    with pytest.raises(ProviderTimeoutError):
        client.generate_structured("claim_intake", "instructions", {}, Answer)

    assert calls["count"] == 1
    assert sleeps == []


def test_non_retryable_provider_error_is_typed(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(400, json={"error": "bad request"})

    client, _ = _llm_provider(settings, handler)
    with pytest.raises(ProviderError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert calls["count"] == 1
    assert exc_info.value.code == "provider_request_rejected"
    assert exc_info.value.retryable is False


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        '{"missing": "value"}',
        '{"value": 123}',
    ],
)
def test_malformed_structured_output_is_typed(settings, content):
    client, _ = _llm_provider(settings, lambda request: _chat_response(content), retries=0)
    with pytest.raises(ProviderMalformedOutputError):
        client.generate_structured("task", "instructions", {}, Answer)


def test_schema_validation_failure_logs_category_without_output(settings, caplog):
    private_output = "private-output-must-not-appear-in-logs"
    client, _ = _llm_provider(
        settings,
        lambda request: _chat_response(json.dumps({"value": {"secret": private_output}})),
        retries=0,
    )
    caplog.set_level("WARNING", logger="app.shared.providers.chat_completions")

    with pytest.raises(ProviderMalformedOutputError):
        client.generate_structured("claim_intake", "instructions", {}, Answer)

    event = next(
        record
        for record in caplog.records
        if record.getMessage() == "llm_provider_malformed_output"
    )
    assert event.failure_kind == "schema_validation"
    assert private_output not in caplog.text


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": ["not", "text"]}}]}),
    ],
)
def test_malformed_chat_responses_are_typed(settings, response):
    client, _ = _llm_provider(settings, lambda request: response, retries=0)
    with pytest.raises(ProviderMalformedOutputError):
        client.generate_structured("task", "instructions", {}, Answer)


def test_connection_errors_retry_then_raise_typed_provider_error(settings):
    calls = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ConnectError("connection refused", request=request)

    client, _ = _llm_provider(settings, handler, retries=1, sleeps=sleeps)
    with pytest.raises(ProviderError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert exc_info.value.retryable is True
    assert calls["count"] == 2
    assert sleeps == [0.25]


def test_provider_logs_metadata_without_request_or_response_content(settings, caplog):
    prompt_secret = "synthetic-claim-description-must-not-be-logged"
    response_secret = "private-model-output-must-not-be-logged"
    caplog.set_level("INFO")
    client, _ = _llm_provider(
        settings,
        lambda request: _chat_response(json.dumps({"value": response_secret})),
        retries=0,
    )

    client.generate_structured(
        "claim_intake", "instructions", {"description": prompt_secret}, Answer
    )

    assert any(
        record.name == "app.shared.providers.chat_completions"
        and getattr(record, "provider", None) == "groq"
        and getattr(record, "task", None) == "claim_intake"
        for record in caplog.records
    )
    assert prompt_secret not in caplog.text
    assert response_secret not in caplog.text


class _StubLLMProvider:
    def __init__(self, provider: str, *, error: Exception | None = None, configured=True):
        self.provider = provider
        self.model = f"{provider}-model"
        self.is_configured = configured
        self.error = error
        self.calls = 0

    def generate_structured(self, task, instructions, payload, response_model):
        self.calls += 1
        if self.error:
            raise self.error
        value = response_model.model_validate({"value": self.provider})
        return StructuredLLMResult(value, self.provider, self.model)


def test_router_returns_ollama_result_without_contacting_cloud():
    ollama = _StubLLMProvider("ollama")
    groq = _StubLLMProvider("groq")
    openai = _StubLLMProvider("openai")
    router = FallbackStructuredLLMClient(
        [ollama, groq, openai],
        cloud_fallback_enabled=True,
    )

    result = router.generate_structured("task", "instructions", {}, Answer)

    assert result.value.value == "ollama"
    assert (ollama.calls, groq.calls, openai.calls) == (1, 0, 0)


def test_missing_cloud_credentials_do_not_block_local_success():
    ollama = _StubLLMProvider("ollama")
    groq = _StubLLMProvider("groq", configured=False)
    openai = _StubLLMProvider("openai", configured=False)
    router = FallbackStructuredLLMClient(
        [ollama, groq, openai],
        cloud_fallback_enabled=True,
    )

    result = router.generate_structured("task", "instructions", {}, Answer)

    assert result.provider == "ollama"
    assert (ollama.calls, groq.calls, openai.calls) == (1, 0, 0)


def test_factory_constructs_the_fixed_provider_order(settings):
    client = _build_llm_client(settings)

    assert [provider.provider for provider in client._providers] == [
        "ollama",
        "groq",
        "openai",
    ]


def test_router_falls_through_in_order_when_cloud_is_enabled():
    ollama = _StubLLMProvider("ollama", error=ProviderError("offline"))
    groq = _StubLLMProvider("groq", error=ProviderError("rate limited"))
    openai = _StubLLMProvider("openai")
    router = FallbackStructuredLLMClient(
        [ollama, groq, openai],
        cloud_fallback_enabled=True,
    )

    result = router.generate_structured("task", "instructions", {}, Answer)

    assert result.value.value == "openai"
    assert (ollama.calls, groq.calls, openai.calls) == (1, 1, 1)


def test_router_returns_groq_result_without_calling_openai():
    ollama = _StubLLMProvider("ollama", error=ProviderError("offline"))
    groq = _StubLLMProvider("groq")
    openai = _StubLLMProvider("openai")
    router = FallbackStructuredLLMClient(
        [ollama, groq, openai],
        cloud_fallback_enabled=True,
    )

    result = router.generate_structured("task", "instructions", {}, Answer)

    assert result.provider == "groq"
    assert (ollama.calls, groq.calls, openai.calls) == (1, 1, 0)


def test_router_aggregates_failures_without_exposing_provider_messages():
    ollama = _StubLLMProvider("ollama", error=ProviderError("private prompt contents"))
    groq = _StubLLMProvider("groq", error=ProviderError("private upstream response"))
    openai = _StubLLMProvider("openai", error=ProviderError("private authentication detail"))
    router = FallbackStructuredLLMClient(
        [ollama, groq, openai],
        cloud_fallback_enabled=True,
    )

    with pytest.raises(ProviderError) as exc_info:
        router.generate_structured("task", "instructions", {}, Answer)

    assert exc_info.value.code == "provider_unavailable"
    assert exc_info.value.details == {"providers_tried": ["ollama", "groq", "openai"]}
    assert "private" not in str(exc_info.value)
    assert (ollama.calls, groq.calls, openai.calls) == (1, 1, 1)


def test_router_does_not_contact_cloud_when_disabled():
    ollama = _StubLLMProvider("ollama", error=ProviderError("offline"))
    groq = _StubLLMProvider("groq")
    openai = _StubLLMProvider("openai")
    router = FallbackStructuredLLMClient(
        [ollama, groq, openai],
        cloud_fallback_enabled=False,
    )

    with pytest.raises(ProviderError) as exc_info:
        router.generate_structured("task", "instructions", {}, Answer)

    assert exc_info.value.code == "provider_unavailable"
    assert (ollama.calls, groq.calls, openai.calls) == (1, 0, 0)


def test_router_does_not_fallback_for_application_validation_errors():
    ollama = _StubLLMProvider("ollama", error=ValidationAppError("invalid input"))
    groq = _StubLLMProvider("groq")
    router = FallbackStructuredLLMClient(
        [ollama, groq],
        cloud_fallback_enabled=True,
    )

    with pytest.raises(ValidationAppError):
        router.generate_structured("task", "instructions", {}, Answer)

    assert (ollama.calls, groq.calls) == (1, 0)


def _sarvam(settings, handler):
    settings = settings.model_copy(update={"sarvam_api_key": SecretStr("test-key-not-a-secret")})
    return SarvamVoiceProvider(settings, transport=httpx.MockTransport(handler))


def test_sarvam_transcription_parses_and_sends_auth_header(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["api-subscription-key"] == "test-key-not-a-secret"
        assert request.url.path == "/speech-to-text"
        assert request.content.count(b'name="mode"') == 1
        assert b"transcribe" in request.content
        return httpx.Response(
            200,
            json={"transcript": "  hello  ", "language_code": "hi-IN", "confidence": 0.8},
        )

    provider = _sarvam(settings, handler)
    result = provider.transcribe(b"audio-bytes", "hi-IN")
    assert result.text == "hello"
    assert result.language_code == "hi-IN"
    assert result.confidence == 0.8


def test_sarvam_missing_key_and_malformed_output(settings):
    provider = SarvamVoiceProvider(settings)
    with pytest.raises(ProviderError) as exc_info:
        provider.transcribe(b"audio", "en-IN")
    assert exc_info.value.code == "voice_not_configured"

    provider = _sarvam(settings, lambda request: httpx.Response(200, json={"nope": 1}))
    with pytest.raises(ProviderMalformedOutputError):
        provider.transcribe(b"audio", "en-IN")


def test_sarvam_timeout_and_upstream_error(settings):
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    provider = _sarvam(settings, timeout_handler)
    with pytest.raises(ProviderTimeoutError):
        provider.transcribe(b"audio", "en-IN")

    provider = _sarvam(settings, lambda request: httpx.Response(502))
    with pytest.raises(ProviderError):
        provider.transcribe(b"audio", "en-IN")


def test_sarvam_synthesis_decodes_audio(settings):
    audio = b"RIFFwavdata"
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/text-to-speech"
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"audios": [base64.b64encode(audio).decode()], "mime_type": "audio/wav"},
        )

    provider = _sarvam(settings, handler)
    result = provider.synthesize("hello", "en-IN")
    assert result.audio == audio
    assert result.mime_type == "audio/wav"
    assert captured["payload"] == {
        "text": "hello",
        "target_language_code": "en-IN",
        "speaker": "shubh",
        "model": "bulbul:v3",
    }


def test_sarvam_synthesis_rejects_malformed_audio(settings):
    provider = _sarvam(settings, lambda request: httpx.Response(200, json={"audios": []}))
    with pytest.raises(ProviderMalformedOutputError):
        provider.synthesize("hello", "en-IN")


def test_sarvam_validates_empty_inputs_before_http(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    provider = _sarvam(settings, handler)
    with pytest.raises(ProviderError) as exc_info:
        provider.transcribe(b"", "en-IN")
    assert exc_info.value.code == "invalid_audio"
    assert exc_info.value.status_code == 422
    assert exc_info.value.retryable is False

    with pytest.raises(ProviderError) as exc_info:
        provider.synthesize("   ", "en-IN")
    assert exc_info.value.code == "invalid_text"
    assert exc_info.value.status_code == 422
    assert exc_info.value.retryable is False
    assert calls["count"] == 0


def test_sarvam_transcription_confidence_out_of_range_becomes_none(settings):
    captured: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content
        return httpx.Response(
            200,
            json={"transcript": "  hello  ", "confidence": 1.5},
        )

    provider = _sarvam(settings, handler)
    result = provider.transcribe(b"audio-bytes", "hi-IN", filename="clip.wav")
    assert result.text == "hello"
    assert result.language_code == "hi-IN"
    assert result.confidence is None
    assert b"saaras:v4" in captured["body"]
    assert b"transcribe" in captured["body"]
    assert b"hi-IN" in captured["body"]
    assert b"clip.wav" in captured["body"]


def test_sarvam_synthesis_sends_voice_payload_and_rejects_invalid_base64(settings):
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "audios": [base64.b64encode(b"RIFFdata").decode()],
                "mime_type": "audio/mpeg",
            },
        )

    provider = _sarvam(settings, handler)
    result = provider.synthesize("hello", "hi-IN", voice="anushka")
    assert result.audio == b"RIFFdata"
    assert result.mime_type == "audio/mpeg"
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["speaker"] == "anushka"
    assert payload["target_language_code"] == "hi-IN"
    assert payload["model"] == "bulbul:v3"

    bad = _sarvam(
        settings,
        lambda request: httpx.Response(200, json={"audios": ["!!!not-base64!!!"]}),
    )
    with pytest.raises(ProviderMalformedOutputError):
        bad.synthesize("hello", "en-IN")


def test_sarvam_synthesis_rejection_logs_safe_upstream_status(settings, caplog):
    response_body = "provider error includes sensitive upstream detail"
    provider = _sarvam(settings, lambda request: httpx.Response(400, text=response_body))

    with pytest.raises(ProviderError) as exc_info:
        provider.synthesize("private rider text", "en-IN")

    assert exc_info.value.code == "provider_request_rejected"
    event = next(
        record
        for record in caplog.records
        if record.getMessage() == "sarvam_synthesis_request_rejected"
    )
    assert event.status_code == 400
    assert event.model == "bulbul:v3"
    assert "private rider text" not in caplog.text
    assert response_body not in caplog.text


@pytest.mark.parametrize(
    ("status", "expected_code", "retryable"),
    [
        (400, "provider_request_rejected", False),
        (429, "provider_unavailable", True),
        (503, "provider_unavailable", True),
    ],
)
def test_sarvam_maps_http_status_errors(settings, status, expected_code, retryable):
    provider = _sarvam(settings, lambda request: httpx.Response(status))
    with pytest.raises(ProviderError) as exc_info:
        provider.transcribe(b"audio", "en-IN")
    assert exc_info.value.code == expected_code
    assert exc_info.value.retryable is retryable
    if status >= 400 and status < 500 and status != 429:
        assert exc_info.value.status_code == 502


def test_sarvam_transcription_logs_rejection_status_without_response_body(settings, caplog):
    secret_detail = "provider response must not be logged"
    provider = _sarvam(
        settings,
        lambda request: httpx.Response(400, text=secret_detail),
    )

    with (
        caplog.at_level("WARNING", logger="app.shared.providers.sarvam"),
        pytest.raises(ProviderError) as exc_info,
    ):
        provider.transcribe(b"audio", "hi-IN")

    assert exc_info.value.code == "provider_request_rejected"
    rejection = next(
        record
        for record in caplog.records
        if record.getMessage() == "sarvam_transcription_request_rejected"
    )
    assert rejection.status_code == 400
    assert secret_detail not in caplog.text


def test_sarvam_transport_errors_and_synthesis_timeout(settings):
    def connect_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable", request=request)

    provider = _sarvam(settings, connect_error)
    with pytest.raises(ProviderError) as exc_info:
        provider.transcribe(b"audio", "en-IN")
    assert exc_info.value.retryable is True

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider = _sarvam(settings, timeout)
    with pytest.raises(ProviderTimeoutError):
        provider.synthesize("hello", "en-IN")
