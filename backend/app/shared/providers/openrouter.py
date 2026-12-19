"""OpenRouter structured-output client.

Callers supply a strict Pydantic response model. Provider errors, timeouts,
and malformed model output are typed errors; nothing is logged except metadata.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.shared.core.config import Settings
from app.shared.core.errors import ProviderError, ProviderMalformedOutputError, ProviderTimeoutError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class OpenRouterClient(Protocol):
    def generate_structured(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        response_model: type[T],
    ) -> T: ...


def _strip_code_fences(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


class HttpOpenRouterClient:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._sleep = sleep

    def generate_structured(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        response_model: type[T],
    ) -> T:
        api_key = (
            self._settings.openrouter_api_key.get_secret_value()
            if self._settings.openrouter_api_key
            else None
        )
        if not api_key:
            raise ProviderError(
                "LLM provider is not configured.",
                code="llm_not_configured",
                retryable=False,
            )

        url = self._settings.openrouter_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "X-Title": "Assura",
        }
        if self._settings.openrouter_app_url:
            headers["HTTP-Referer"] = self._settings.openrouter_app_url

        body = {
            "model": self._settings.openrouter_model,
            "messages": [
                {"role": "system", "content": instructions},
                {
                    "role": "user",
                    "content": json.dumps(payload, ensure_ascii=True),
                },
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0,
        }

        max_attempts = self._settings.openrouter_max_retries + 1
        last_error: Exception | None = None

        for attempt in range(max_attempts):
            started = time.perf_counter()
            try:
                with httpx.Client(
                    timeout=self._settings.openrouter_timeout_seconds,
                    transport=self._transport,
                ) as client:
                    response = client.post(url, headers=headers, json=body)
            except httpx.TimeoutException as exc:
                last_error = ProviderTimeoutError("LLM provider timed out.")
                logger.warning("openrouter_timeout", extra={"task": task, "attempt": attempt + 1})
                if attempt < max_attempts - 1:
                    self._sleep(min(2.0, 0.25 * (2**attempt)))
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = ProviderError("LLM provider is unavailable.")
                logger.warning(
                    "openrouter_http_error", extra={"task": task, "attempt": attempt + 1}
                )
                if attempt < max_attempts - 1:
                    self._sleep(min(2.0, 0.25 * (2**attempt)))
                    continue
                raise last_error from exc

            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            if response.status_code == 429 or response.status_code >= 500:
                last_error = ProviderError(
                    "LLM provider is temporarily unavailable.",
                    code="provider_rate_limited"
                    if response.status_code == 429
                    else "provider_unavailable",
                    retryable=True,
                )
                logger.warning(
                    "openrouter_retryable_status",
                    extra={
                        "task": task,
                        "attempt": attempt + 1,
                        "status_code": response.status_code,
                        "latency_ms": latency_ms,
                    },
                )
                if attempt < max_attempts - 1:
                    self._sleep(min(2.0, 0.25 * (2**attempt)))
                    continue
                raise last_error

            if 400 <= response.status_code < 500:
                logger.warning(
                    "openrouter_request_rejected",
                    extra={
                        "task": task,
                        "status_code": response.status_code,
                        "latency_ms": latency_ms,
                    },
                )
                raise ProviderError(
                    "LLM provider rejected the request.",
                    code="provider_request_rejected",
                    status_code=502,
                    retryable=False,
                )

            logger.info(
                "openrouter_completed",
                extra={"task": task, "latency_ms": latency_ms},
            )
            return self._parse_response(response, response_model)

        raise last_error or ProviderError("LLM provider is unavailable.")

    @staticmethod
    def _parse_response(response: httpx.Response, response_model: type[T]) -> T:
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("content is not a string")
            data = json.loads(_strip_code_fences(content))
            if not isinstance(data, dict):
                raise TypeError("content is not a JSON object")
            return response_model.model_validate(data)
        except (ValueError, KeyError, IndexError, TypeError, ValidationError) as exc:
            raise ProviderMalformedOutputError(
                "LLM provider returned malformed structured output."
            ) from exc
