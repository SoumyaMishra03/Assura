"""Injectable provider fakes used by unit/API tests and local demos."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.shared.core.errors import ProviderMalformedOutputError
from app.shared.providers.sarvam import AudioResult, Transcript
from app.shared.providers.structured_llm import StructuredLLMResult

T = TypeVar("T", bound=BaseModel)


class FakeStructuredLLMClient:
    """Returns canned structured outputs with deterministic provider metadata."""

    def __init__(
        self,
        responses: dict[str, Any] | None = None,
        *,
        default: Any = None,
        errors: list[Exception] | None = None,
        provider: str = "fake",
        model: str = "fake-model",
    ) -> None:
        self.responses = responses or {}
        self.default = default
        self.errors = list(errors or [])
        self.provider = provider
        self.model = model
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def generate_structured(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        response_model: type[T],
    ) -> StructuredLLMResult[T]:
        self.calls.append((task, payload))
        if self.errors:
            raise self.errors.pop(0)
        data = self.responses.get(task, self.default)
        if callable(data):
            data = data(payload)
        if data is None:
            raise AssertionError(f"No fake response configured for task {task!r}")
        try:
            value = response_model.model_validate(data)
        except ValidationError as exc:
            raise ProviderMalformedOutputError(
                "LLM provider returned malformed structured output."
            ) from exc
        return StructuredLLMResult(value=value, provider=self.provider, model=self.model)


class FakeVoiceProvider:
    def __init__(
        self,
        *,
        transcript: str = "Demo transcript",
        language: str = "en-IN",
        confidence: float | None = 0.9,
        audio: bytes = b"RIFFfakewav",
        errors: list[Exception] | None = None,
    ) -> None:
        self.transcript = transcript
        self.language = language
        self.confidence = confidence
        self.audio = audio
        self.errors = list(errors or [])
        self.transcribe_calls: list[tuple[int, str]] = []
        self.synthesize_calls: list[tuple[str, str, str | None]] = []

    def transcribe(self, audio: bytes, language: str, *, filename: str = "audio.wav") -> Transcript:
        self.transcribe_calls.append((len(audio), language))
        if self.errors:
            raise self.errors.pop(0)
        return Transcript(
            text=self.transcript,
            language_code=self.language,
            confidence=self.confidence,
        )

    def synthesize(self, text: str, language: str, voice: str | None = None) -> AudioResult:
        self.synthesize_calls.append((text, language, voice))
        if self.errors:
            raise self.errors.pop(0)
        return AudioResult(audio=self.audio)


def as_callable(value: Any) -> Callable[[dict[str, Any]], Any]:
    return value if callable(value) else lambda _payload: value
