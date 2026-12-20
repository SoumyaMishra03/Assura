"""Shared voice route tests with the fake provider."""

from __future__ import annotations

from app.shared.deps import get_text_translation_provider
from app.shared.providers.translation import TranslationResult

from tests.conftest import RIDER_1

HEADERS = {"X-Rider-Id": str(RIDER_1)}


class FakeTranslationProvider:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def translate(
        self,
        text: str,
        *,
        source_language_code: str,
        target_language_code: str,
    ) -> TranslationResult:
        self.calls.append((text, source_language_code, target_language_code))
        return TranslationResult(
            translated_text="नमस्ते",
            source_language_code=source_language_code,
            target_language_code=target_language_code,
        )


def test_transcription_route_uses_injected_provider(client):
    response = client.post(
        "/api/v1/voice/transcriptions",
        headers=HEADERS,
        data={"language": "hi-IN"},
        files={"file": ("note.wav", b"RIFFaudio", "audio/wav")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "Demo transcript"
    assert body["language_code"] == "en-IN"
    assert body["confidence"] == 0.9
    assert body["provider"] == "sarvam"


def test_transcription_requires_audio_and_rider_header(client):
    no_rider = client.post(
        "/api/v1/voice/transcriptions",
        files={"file": ("note.wav", b"RIFFaudio", "audio/wav")},
    )
    assert no_rider.status_code == 400

    empty = client.post(
        "/api/v1/voice/transcriptions",
        headers=HEADERS,
        files={"file": ("note.wav", b"", "audio/wav")},
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_file"


def test_voice_language_catalog_returns_supported_locales(client):
    response = client.get("/api/v1/voice/languages", headers=HEADERS)

    assert response.status_code == 200
    languages = response.json()["languages"]
    assert [language["code"] for language in languages] == [
        "en-IN",
        "hi-IN",
        "bn-IN",
        "kn-IN",
        "ta-IN",
        "te-IN",
    ]
    assert all(
        language["speech_input"] and language["translation"] and language["speech_output"]
        for language in languages
    )


def test_voice_language_catalog_requires_rider_header(client):
    response = client.get("/api/v1/voice/languages")

    assert response.status_code == 400


def test_voice_language_catalog_is_in_openapi(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert "/api/v1/voice/languages" in response.json()["paths"]
    assert "/api/v1/voice/translations" in response.json()["paths"]


def test_translation_route_uses_injected_provider(client):
    provider = FakeTranslationProvider()
    client.app.dependency_overrides[get_text_translation_provider] = lambda: provider

    response = client.post(
        "/api/v1/voice/translations",
        headers=HEADERS,
        json={
            "text": "Hello",
            "source_language_code": "en-IN",
            "target_language_code": "hi-IN",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "translated_text": "नमस्ते",
        "source_language_code": "en-IN",
        "target_language_code": "hi-IN",
    }
    assert provider.calls == [("Hello", "en-IN", "hi-IN")]


def test_translation_route_validates_rider_locales_and_length(client):
    unsupported = client.post(
        "/api/v1/voice/translations",
        headers=HEADERS,
        json={
            "text": "Hello",
            "source_language_code": "fr-FR",
            "target_language_code": "hi-IN",
        },
    )
    too_long = client.post(
        "/api/v1/voice/translations",
        headers=HEADERS,
        json={
            "text": "a" * 2001,
            "source_language_code": "en-IN",
            "target_language_code": "hi-IN",
        },
    )
    no_rider = client.post(
        "/api/v1/voice/translations",
        json={
            "text": "Hello",
            "source_language_code": "en-IN",
            "target_language_code": "hi-IN",
        },
    )

    assert unsupported.status_code == 422
    assert too_long.status_code == 422
    assert no_rider.status_code == 400


def test_synthesis_route_returns_audio(client):
    response = client.post(
        "/api/v1/voice/syntheses",
        headers=HEADERS,
        json={"text": "Hello rider", "language_code": "en-IN"},
    )
    assert response.status_code == 200
    assert response.content == b"RIFFfakewav"
    assert response.headers["content-type"].startswith("audio/wav")


def test_synthesis_validates_payload(client):
    response = client.post(
        "/api/v1/voice/syntheses",
        headers=HEADERS,
        json={"text": "", "language_code": "en-IN"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
