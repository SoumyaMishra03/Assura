"""OpenAI-compatible structured chat-completions adapter."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from app.shared.core.errors import ProviderError, ProviderMalformedOutputError, ProviderTimeoutError
from app.shared.providers.structured_llm import StructuredLLMResult

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

OLLAMA_BASE_URL = "http://localhost:11434/v1"
GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENAI_BASE_URL = "https://api.openai.com/v1"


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


class OpenAICompatibleChatProvider:
    """Generate validated JSON through an OpenAI-compatible chat endpoint."""

    def __init__(
        self,
        *,
        provider: str,
        base_url: str,
        model: str | None,
        api_key: SecretStr | None,
        timeout_seconds: float,
        max_retries: int,
        retry_max_delay_seconds: float,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.provider = provider
        self.base_url = base_url.rstrip("/")
        self.model = model.strip() if model else None
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._retry_max_delay_seconds = retry_max_delay_seconds
        self._transport = transport
        self._sleep = sleep

    @property
    def is_configured(self) -> bool:
        if not self.model:
            return False
        if self.provider == "ollama":
            return True
        return bool(self._api_key and self._api_key.get_secret_value())

    def generate_structured(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        response_model: type[T],
    ) -> StructuredLLMResult[T]:
        if not self.is_configured or self.model is None:
            raise ProviderError(
                "LLM provider is not configured.",
                code="llm_not_configured",
                retryable=False,
            )

        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self._api_key and self._api_key.get_secret_value():
            headers["Authorization"] = f"Bearer {self._api_key.get_secret_value()}"

        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=True)},
            ],
            "response_format": self._response_format(response_model),
            "temperature": 0,
        }

        max_attempts = self._max_retries + 1
        for attempt in range(max_attempts):
            started = time.perf_counter()
            try:
                with httpx.Client(
                    timeout=self._timeout_seconds,
                    transport=self._transport,
                ) as client:
                    response = client.post(url, headers=headers, json=body)
            except httpx.TimeoutException as exc:
                error = ProviderTimeoutError(
                    "LLM provider timed out.",
                    retryable=True,
                )
                self._log_failure("timeout", task, attempt, latency_ms=None)
                if attempt < max_attempts - 1:
                    self._sleep(self._backoff_delay(attempt))
                    continue
                raise error from exc
            except httpx.HTTPError as exc:
                error = ProviderError(
                    "LLM provider is unavailable.",
                    code="provider_unavailable",
                    retryable=True,
                )
                self._log_failure("http_error", task, attempt, latency_ms=None)
                if attempt < max_attempts - 1:
                    self._sleep(self._backoff_delay(attempt))
                    continue
                raise error from exc

            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            if response.status_code == 429 or response.status_code >= 500:
                error = ProviderError(
                    "LLM provider is temporarily unavailable.",
                    code=(
                        "provider_rate_limited"
                        if response.status_code == 429
                        else "provider_unavailable"
                    ),
                    retryable=True,
                )
                logger.warning(
                    "llm_provider_retryable_status",
                    extra={
                        "provider": self.provider,
                        "model": self.model,
                        "task": task,
                        "attempt": attempt + 1,
                        "status_code": response.status_code,
                        "latency_ms": latency_ms,
                    },
                )
                if attempt < max_attempts - 1:
                    self._sleep(self._retry_after_delay(response, attempt))
                    continue
                raise error

            if response.status_code >= 400:
                logger.warning(
                    "llm_provider_request_rejected",
                    extra={
                        "provider": self.provider,
                        "model": self.model,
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

            try:
                value = self._parse_response(response, response_model)
            except ProviderMalformedOutputError as exc:
                failure_kind = (
                    "schema_validation"
                    if isinstance(exc.__cause__, ValidationError)
                    else "response_parsing"
                )
                logger.warning(
                    "llm_provider_malformed_output",
                    extra={
                        "provider": self.provider,
                        "model": self.model,
                        "task": task,
                        "failure_kind": failure_kind,
                        "latency_ms": latency_ms,
                    },
                )
                raise

            logger.info(
                "llm_provider_completed",
                extra={
                    "provider": self.provider,
                    "model": self.model,
                    "task": task,
                    "latency_ms": latency_ms,
                },
            )
            return StructuredLLMResult(value=value, provider=self.provider, model=self.model)

        raise ProviderError("LLM provider is unavailable.", code="provider_unavailable")

    def _response_format(self, response_model: type[BaseModel]) -> dict[str, Any]:
        if self.provider != "ollama":
            return {"type": "json_object"}
        return {
            "type": "json_schema",
            "json_schema": {
                "name": response_model.__name__,
                "schema": response_model.model_json_schema(),
            },
        }

    def _log_failure(
        self,
        event: str,
        task: str,
        attempt: int,
        *,
        latency_ms: float | None,
    ) -> None:
        logger.warning(
            f"llm_provider_{event}",
            extra={
                "provider": self.provider,
                "model": self.model,
                "task": task,
                "attempt": attempt + 1,
                "latency_ms": latency_ms,
            },
        )

    def _backoff_delay(self, attempt: int) -> float:
        return min(self._retry_max_delay_seconds, 0.25 * (2**attempt))

    def _retry_after_delay(self, response: httpx.Response, attempt: int) -> float:
        value = response.headers.get("Retry-After")
        if value is not None:
            try:
                delay = float(value)
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(value)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=UTC)
                    delay = (retry_at - datetime.now(UTC)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    delay = self._backoff_delay(attempt)
            return min(self._retry_max_delay_seconds, max(0.0, delay))
        return self._backoff_delay(attempt)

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
