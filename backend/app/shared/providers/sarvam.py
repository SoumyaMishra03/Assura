"""Sarvam voice provider adapter (speech-to-text and text-to-speech).

Feature modules depend on the ``VoiceProvider`` protocol and never call Sarvam
directly. Provider failures are typed and do not leak request/response bodies.
"""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.shared.core.config import Settings
from app.shared.core.errors import ProviderError, ProviderMalformedOutputError, ProviderTimeoutError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Transcript:
    text: str
    language_code: str
    provider: str = "sarvam"
    confidence: float | None = None


@dataclass(frozen=True)
class AudioResult:
    audio: bytes
    mime_type: str = "audio/wav"
    provider: str = "sarvam"


class VoiceProvider(Protocol):
    def transcribe(
        self, audio: bytes, language: str, *, filename: str = "audio.wav"
    ) -> Transcript: ...

    def synthesize(self, text: str, language: str, voice: str | None = None) -> AudioResult: ...


class SarvamVoiceProvider:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        api_key = (
            self._settings.sarvam_api_key.get_secret_value()
            if self._settings.sarvam_api_key
            else None
        )
        if not api_key:
            raise ProviderError(
                "Voice provider is not configured.",
                code="voice_not_configured",
                retryable=False,
            )
        return {"api-subscription-key": api_key}

    def transcribe(self, audio: bytes, language: str, *, filename: str = "audio.wav") -> Transcript:
        if not audio:
            raise ProviderError(
                "Audio input is empty.",
                code="invalid_audio",
                status_code=422,
                retryable=False,
            )
        url = self._settings.sarvam_base_url.rstrip("/") + "/speech-to-text"
        try:
            with httpx.Client(
                timeout=self._settings.sarvam_timeout_seconds,
                transport=self._transport,
            ) as client:
                response = client.post(
                    url,
                    headers=self._headers(),
                    files={"file": (filename, audio, "application/octet-stream")},
                    data={
                        "model": self._settings.sarvam_stt_model,
                        "mode": "transcribe",
                        "language_code": language,
                    },
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Voice provider timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("Voice provider is unavailable.") from exc

        if response.status_code == 429 or response.status_code >= 500:
            logger.warning(
                "sarvam_transcription_provider_unavailable",
                extra={"status_code": response.status_code},
            )
            raise ProviderError("Voice provider is temporarily unavailable.")
        if response.status_code >= 400:
            logger.warning(
                "sarvam_transcription_request_rejected",
                extra={"status_code": response.status_code},
            )
            raise ProviderError(
                "Voice provider rejected the request.",
                code="provider_request_rejected",
                status_code=502,
                retryable=False,
            )

        try:
            body = response.json()
            text = body.get("transcript")
            if not isinstance(text, str):
                raise TypeError("missing transcript")
            language_code = body.get("language_code") or language
            confidence = body.get("confidence")
            if confidence is not None:
                confidence = float(confidence)
                if not 0.0 <= confidence <= 1.0:
                    confidence = None
        except (ValueError, TypeError) as exc:
            raise ProviderMalformedOutputError(
                "Voice provider returned malformed transcription output."
            ) from exc

        logger.info("sarvam_transcription_completed")
        return Transcript(
            text=text.strip(),
            language_code=str(language_code),
            confidence=confidence,
        )

    def synthesize(self, text: str, language: str, voice: str | None = None) -> AudioResult:
        if not text.strip():
            raise ProviderError(
                "Text input is empty.",
                code="invalid_text",
                status_code=422,
                retryable=False,
            )
        url = self._settings.sarvam_base_url.rstrip("/") + "/text-to-speech"
        payload: dict[str, Any] = {
            "text": text,
            "target_language_code": language,
            "speaker": voice or self._settings.sarvam_tts_speaker,
            "model": self._settings.sarvam_tts_model,
        }
        try:
            with httpx.Client(
                timeout=self._settings.sarvam_timeout_seconds,
                transport=self._transport,
            ) as client:
                response = client.post(url, headers=self._headers(), json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Voice provider timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("Voice provider is unavailable.") from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise ProviderError("Voice provider is temporarily unavailable.")
        if response.status_code >= 400:
            logger.warning(
                "sarvam_synthesis_request_rejected",
                extra={
                    "status_code": response.status_code,
                    "model": self._settings.sarvam_tts_model,
                    "language_code": language,
                    "speaker": payload["speaker"],
                },
            )
            raise ProviderError(
                "Voice provider rejected the request.",
                code="provider_request_rejected",
                status_code=502,
                retryable=False,
            )

        try:
            body = response.json()
            audios = body.get("audios")
            if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
                raise TypeError("missing audios")
            audio = base64.b64decode(audios[0])
            mime_type = body.get("mime_type") or "audio/wav"
        except (ValueError, TypeError) as exc:
            raise ProviderMalformedOutputError(
                "Voice provider returned malformed speech output."
            ) from exc

        logger.info("sarvam_synthesis_completed")
        return AudioResult(audio=audio, mime_type=str(mime_type))
