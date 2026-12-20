from __future__ import annotations

import json

import httpx
import pytest
from app.shared.core.errors import (
    ProviderError,
    ProviderMalformedOutputError,
    ProviderTimeoutError,
    ValidationAppError,
)
from app.shared.providers.sarvam_translation import SarvamTextTranslationProvider
from pydantic import SecretStr


def _provider(settings, handler):
    configured = settings.model_copy(
        update={
            "sarvam_api_key": SecretStr("test-key-not-a-secret"),
            "sarvam_translation_model": "sarvam-translate:test",
        }
    )
    return SarvamTextTranslationProvider(
        configured,
        transport=httpx.MockTransport(handler),
    )


def test_sarvam_translation_sends_expected_request_and_parses_response(settings):
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["json"] = json.loads(request.read())
        return httpx.Response(200, json={"translated_text": "नमस्ते"})

    result = _provider(settings, handler).translate(
        "Hello",
        source_language_code="en-IN",
        target_language_code="hi-IN",
    )

    assert result.translated_text == "नमस्ते"
    assert result.source_language_code == "en-IN"
    assert result.target_language_code == "hi-IN"
    assert captured["url"] == "https://api.sarvam.ai/translate"
    assert captured["headers"]["api-subscription-key"] == "test-key-not-a-secret"
    assert captured["json"] == {
        "input": "Hello",
        "source_language_code": "en-IN",
        "target_language_code": "hi-IN",
        "model": "sarvam-translate:test",
    }


def test_same_language_translation_returns_input_without_provider_call(settings):
    def unexpected_call(request: httpx.Request) -> httpx.Response:
        raise AssertionError("same-language translation must not call Sarvam")

    configured = settings.model_copy(update={"sarvam_api_key": None})
    provider = SarvamTextTranslationProvider(
        configured,
        transport=httpx.MockTransport(unexpected_call),
    )

    result = provider.translate(
        " Keep this unchanged ",
        source_language_code="en-IN",
        target_language_code="en-IN",
    )

    assert result.translated_text == " Keep this unchanged "
    assert result.source_language_code == "en-IN"
    assert result.target_language_code == "en-IN"


@pytest.mark.parametrize(
    ("text", "source", "target", "expected_code"),
    [
        ("   ", "en-IN", "hi-IN", "invalid_translation_input"),
        ("a" * 2001, "en-IN", "hi-IN", "translation_text_too_long"),
        ("Hello", "fr-FR", "hi-IN", "unsupported_translation_language"),
        ("Hello", "en-IN", "fr-FR", "unsupported_translation_language"),
    ],
)
def test_sarvam_translation_rejects_invalid_input_before_http(
    settings, text, source, target, expected_code
):
    def unexpected_call(request: httpx.Request) -> httpx.Response:
        raise AssertionError("invalid translation input must not call Sarvam")

    provider = _provider(settings, unexpected_call)

    with pytest.raises(ValidationAppError) as exc_info:
        provider.translate(
            text,
            source_language_code=source,
            target_language_code=target,
        )

    assert exc_info.value.code == expected_code


def test_sarvam_translation_rejects_malformed_response(settings):
    provider = _provider(
        settings,
        lambda request: httpx.Response(200, json={"message": "private provider detail"}),
    )

    with pytest.raises(ProviderMalformedOutputError):
        provider.translate(
            "Hello",
            source_language_code="en-IN",
            target_language_code="hi-IN",
        )


@pytest.mark.parametrize(
    ("status_code", "expected_code", "expected_status"),
    [
        (400, "provider_request_rejected", 502),
        (429, "provider_rate_limited", 503),
        (503, "provider_unavailable", 503),
    ],
)
def test_sarvam_translation_maps_http_errors_safely(
    settings, caplog, status_code, expected_code, expected_status
):
    provider_detail = "private provider response detail"
    provider = _provider(
        settings,
        lambda request: httpx.Response(status_code, text=provider_detail),
    )

    with pytest.raises(ProviderError) as exc_info:
        provider.translate(
            "Sensitive rider transcript",
            source_language_code="en-IN",
            target_language_code="hi-IN",
        )

    assert exc_info.value.code == expected_code
    assert exc_info.value.status_code == expected_status
    assert "Sensitive rider transcript" not in caplog.text
    assert provider_detail not in caplog.text


def test_sarvam_translation_maps_timeout(settings):
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("private transport detail", request=request)

    provider = _provider(settings, timeout)

    with pytest.raises(ProviderTimeoutError):
        provider.translate(
            "Hello",
            source_language_code="en-IN",
            target_language_code="hi-IN",
        )
