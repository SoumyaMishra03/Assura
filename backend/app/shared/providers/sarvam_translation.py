"""Sarvam Translate adapter with bounded input and redacted provider errors."""

from __future__ import annotations

import logging
import time

import httpx

from app.shared.core.config import Settings
from app.shared.core.errors import (
    ProviderError,
    ProviderMalformedOutputError,
    ProviderTimeoutError,
    ValidationAppError,
)
from app.shared.providers.translation import (
    MAX_TRANSLATION_CHARACTERS,
    TranslationResult,
)
from app.shared.voice.languages import supports_translation

logger = logging.getLogger(__name__)


class SarvamTextTranslationProvider:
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
                "Translation provider is not configured.",
                code="translation_not_configured",
                retryable=False,
            )
        return {"api-subscription-key": api_key}

    def translate(
        self,
        text: str,
        *,
        source_language_code: str,
        target_language_code: str,
    ) -> TranslationResult:
        if not text.strip():
            raise ValidationAppError(
                "Translation text must not be empty.",
                code="invalid_translation_input",
            )
        if len(text) > MAX_TRANSLATION_CHARACTERS:
            raise ValidationAppError(
                "Translation text exceeds the 2,000-character limit.",
                code="translation_text_too_long",
            )
        if not supports_translation(source_language_code) or not supports_translation(
            target_language_code
        ):
            raise ValidationAppError(
                "Translation language is not supported.",
                code="unsupported_translation_language",
            )
        if source_language_code == target_language_code:
            return TranslationResult(
                translated_text=text,
                source_language_code=source_language_code,
                target_language_code=target_language_code,
            )

        normalized_text = text.strip()
        url = self._settings.sarvam_base_url.rstrip("/") + "/translate"
        payload = {
            "input": normalized_text,
            "source_language_code": source_language_code,
            "target_language_code": target_language_code,
            "model": self._settings.sarvam_translation_model,
        }
        started_at = time.perf_counter()
        try:
            with httpx.Client(
                timeout=self._settings.sarvam_timeout_seconds,
                transport=self._transport,
            ) as client:
                response = client.post(url, headers=self._headers(), json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Translation provider timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("Translation provider is unavailable.") from exc

        latency_ms = round((time.perf_counter() - started_at) * 1000, 2)
        if response.status_code == 429:
            raise ProviderError(
                "Translation provider is temporarily unavailable.",
                code="provider_rate_limited",
            )
        if response.status_code >= 500:
            raise ProviderError("Translation provider is temporarily unavailable.")
        if response.status_code >= 400:
            logger.warning(
                "sarvam_translation_request_rejected",
                extra={
                    "status_code": response.status_code,
                    "model": self._settings.sarvam_translation_model,
                    "source_language_code": source_language_code,
                    "target_language_code": target_language_code,
                },
            )
            raise ProviderError(
                "Translation provider rejected the request.",
                code="provider_request_rejected",
                status_code=502,
                retryable=False,
            )

        try:
            body = response.json()
            translated_text = body.get("translated_text")
            if not isinstance(translated_text, str) or not translated_text.strip():
                raise TypeError("missing translated text")
        except (ValueError, TypeError, AttributeError) as exc:
            raise ProviderMalformedOutputError(
                "Translation provider returned malformed output."
            ) from exc

        logger.info(
            "sarvam_translation_completed",
            extra={
                "model": self._settings.sarvam_translation_model,
                "source_language_code": source_language_code,
                "target_language_code": target_language_code,
                "latency_ms": latency_ms,
            },
        )
        return TranslationResult(
            translated_text=translated_text.strip(),
            source_language_code=source_language_code,
            target_language_code=target_language_code,
        )
