"""Shared voice route tests with the fake provider."""

from __future__ import annotations

from tests.conftest import RIDER_1

HEADERS = {"X-Rider-Id": str(RIDER_1)}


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
