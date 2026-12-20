"""Ordered, local-first structured LLM provider routing."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any, TypeVar

from pydantic import BaseModel

from app.shared.core.errors import ProviderError
from app.shared.providers.structured_llm import StructuredLLMProvider, StructuredLLMResult

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class FallbackStructuredLLMClient:
    """Try local Ollama first, then opt-in cloud providers in configured order."""

    def __init__(
        self,
        providers: Sequence[StructuredLLMProvider],
        *,
        cloud_fallback_enabled: bool,
    ) -> None:
        self._providers = tuple(providers)
        self._cloud_fallback_enabled = cloud_fallback_enabled

    def generate_structured(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        response_model: type[T],
    ) -> StructuredLLMResult[T]:
        errors: list[tuple[str, ProviderError]] = []
        attempted: list[str] = []

        for provider in self._providers:
            if provider.provider != "ollama" and not self._cloud_fallback_enabled:
                logger.info(
                    "llm_provider_skipped",
                    extra={
                        "provider": provider.provider,
                        "task": task,
                        "reason": "cloud_fallback_disabled",
                    },
                )
                continue
            if not provider.is_configured:
                logger.warning(
                    "llm_provider_skipped",
                    extra={
                        "provider": provider.provider,
                        "task": task,
                        "reason": "provider_not_configured",
                    },
                )
                continue

            attempted.append(provider.provider)
            try:
                result = provider.generate_structured(
                    task,
                    instructions,
                    payload,
                    response_model,
                )
            except ProviderError as exc:
                errors.append((provider.provider, exc))
                logger.warning(
                    "llm_provider_fallback",
                    extra={
                        "provider": provider.provider,
                        "task": task,
                        "error_code": exc.code,
                        "retryable": exc.retryable,
                    },
                )
                continue
            return result

        if not attempted:
            raise ProviderError(
                "No configured LLM provider is available for this request.",
                code="llm_not_configured",
                retryable=False,
            )

        raise ProviderError(
            "All eligible LLM providers failed.",
            code="provider_unavailable",
            retryable=any(error.retryable for _, error in errors),
            details={"providers_tried": attempted},
        )
