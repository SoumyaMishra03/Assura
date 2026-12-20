"""Provider-neutral interface for validated structured LLM responses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Generic, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class StructuredLLMResult(Generic[T]):  # noqa: UP046
    """A validated model response and the provider that generated it."""

    value: T
    provider: str
    model: str


class StructuredLLMClient(Protocol):
    """Generate a response validated against the requested Pydantic model."""

    def generate_structured(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        response_model: type[T],
    ) -> StructuredLLMResult[T]: ...


class StructuredLLMProvider(StructuredLLMClient, Protocol):
    """A configured or optional provider adapter in a routing chain."""

    provider: str
    model: str | None
    is_configured: bool
