"""Provider adapter tests with mock HTTP transports (no live credentials)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest
from app.shared.core.errors import (
    ProviderError,
    ProviderMalformedOutputError,
    ProviderTimeoutError,
)
from app.shared.providers.openrouter import HttpOpenRouterClient
from app.shared.providers.sarvam import SarvamVoiceProvider
from pydantic import BaseModel, SecretStr


class Answer(BaseModel):
    value: str


def _chat_response(content: str, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status,
        json={"choices": [{"message": {"content": content}}]},
    )


def _client(settings, handler, sleeps: list[float] | None = None):
    sleeps = sleeps if sleeps is not None else []
    transport = httpx.MockTransport(handler)
    settings = settings.model_copy(
        update={
            "openrouter_api_key": SecretStr("test-key-not-a-secret"),
            "openrouter_max_retries": 2,
        }
    )
    client = HttpOpenRouterClient(settings, transport=transport, sleep=sleeps.append)
    return client, sleeps


def test_missing_api_key_is_typed_and_non_retryable(settings):
    settings = settings.model_copy(update={"openrouter_api_key": None})
    client = HttpOpenRouterClient(settings)
    with pytest.raises(ProviderError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert exc_info.value.code == "llm_not_configured"
    assert exc_info.value.retryable is False


def test_structured_json_output_parses(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-key-not-a-secret"
        assert "response_format" in json.loads(request.content)
        return _chat_response('{"value": "ok"}')

    client, _ = _client(settings, handler)
    result = client.generate_structured("task", "instructions", {"x": 1}, Answer)
    assert result.value == "ok"


def test_code_fenced_json_output_parses(settings):
    client, _ = _client(
        settings, lambda request: _chat_response('```json\n{"value": "fenced"}\n```')
    )
    result = client.generate_structured("task", "instructions", {}, Answer)
    assert result.value == "fenced"


def test_retryable_status_is_retried_then_succeeds(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] < 3:
            return httpx.Response(429, json={"error": "rate limited"})
        return _chat_response('{"value": "recovered"}')

    client, sleeps = _client(settings, handler)
    result = client.generate_structured("task", "instructions", {}, Answer)
    assert result.value == "recovered"
    assert calls["count"] == 3
    assert sleeps == [0.25, 0.5]


def test_retryable_status_exhausts_bounded_retries(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503)

    client, _ = _client(settings, handler)
    with pytest.raises(ProviderError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert calls["count"] == 3
    assert exc_info.value.retryable is True


def test_timeout_is_typed(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client, _ = _client(settings, handler)
    with pytest.raises(ProviderTimeoutError):
        client.generate_structured("task", "instructions", {}, Answer)


def test_non_retryable_4xx_is_rejected_without_retry(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(400, json={"error": "bad request"})

    client, _ = _client(settings, handler)
    with pytest.raises(ProviderError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert calls["count"] == 1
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
    client, _ = _client(settings, lambda request: _chat_response(content))
    with pytest.raises(ProviderMalformedOutputError):
        client.generate_structured("task", "instructions", {}, Answer)


def _sarvam(settings, handler):
    settings = settings.model_copy(update={"sarvam_api_key": SecretStr("test-key-not-a-secret")})
    return SarvamVoiceProvider(settings, transport=httpx.MockTransport(handler))


def test_sarvam_transcription_parses_and_sends_auth_header(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["api-subscription-key"] == "test-key-not-a-secret"
        assert request.url.path == "/speech-to-text"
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

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/text-to-speech"
        return httpx.Response(
            200,
            json={"audios": [base64.b64encode(audio).decode()], "mime_type": "audio/wav"},
        )

    provider = _sarvam(settings, handler)
    result = provider.synthesize("hello", "en-IN")
    assert result.audio == audio
    assert result.mime_type == "audio/wav"


def test_sarvam_synthesis_rejects_malformed_audio(settings):
    provider = _sarvam(settings, lambda request: httpx.Response(200, json={"audios": []}))
    with pytest.raises(ProviderMalformedOutputError):
        provider.synthesize("hello", "en-IN")


def test_openrouter_connection_errors_retry_then_raise_typed_error(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ConnectError("connection refused", request=request)

    client, sleeps = _client(settings, handler)
    with pytest.raises(ProviderError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert exc_info.value.retryable is True
    assert calls["count"] == 3
    assert sleeps == [0.25, 0.5]


def test_openrouter_timeouts_retry_with_backoff_then_raise_timeout(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ReadTimeout("timed out", request=request)

    client, sleeps = _client(settings, handler)
    with pytest.raises(ProviderTimeoutError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert exc_info.value.code == "provider_timeout"
    assert calls["count"] == 3
    assert sleeps == [0.25, 0.5]


def test_openrouter_rate_limit_exhaustion_keeps_rate_limit_code(settings):
    client, sleeps = _client(settings, lambda request: httpx.Response(429))
    with pytest.raises(ProviderError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert exc_info.value.code == "provider_rate_limited"
    assert exc_info.value.retryable is True
    assert sleeps == [0.25, 0.5]


def test_openrouter_rejected_request_sets_referer_and_does_not_retry(settings):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        assert request.headers["HTTP-Referer"] == "https://assura.example.test"
        return httpx.Response(400, json={"error": "bad request"})

    settings = settings.model_copy(update={"openrouter_app_url": "https://assura.example.test"})
    client, _ = _client(settings, handler)
    with pytest.raises(ProviderError) as exc_info:
        client.generate_structured("task", "instructions", {}, Answer)
    assert exc_info.value.code == "provider_request_rejected"
    assert exc_info.value.status_code == 502
    assert exc_info.value.retryable is False
    assert calls["count"] == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json at all"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": ["not", "text"]}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": "[1, 2]"}}]}),
    ],
)
def test_openrouter_malformed_http_responses_are_typed(settings, response):
    client, _ = _client(settings, lambda request: response)
    with pytest.raises(ProviderMalformedOutputError):
        client.generate_structured("task", "instructions", {}, Answer)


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
    assert b"saarika:v2" in captured["body"]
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
    assert payload["model"] == "bulbul:v2"

    bad = _sarvam(
        settings,
        lambda request: httpx.Response(200, json={"audios": ["!!!not-base64!!!"]}),
    )
    with pytest.raises(ProviderMalformedOutputError):
        bad.synthesize("hello", "en-IN")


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
