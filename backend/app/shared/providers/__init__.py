"""Shared LLM and voice provider interfaces, adapters, and fakes."""

from app.shared.providers.chat_completions import OpenAICompatibleChatProvider
from app.shared.providers.fallback import FallbackStructuredLLMClient
from app.shared.providers.sarvam import AudioResult, SarvamVoiceProvider, Transcript, VoiceProvider
from app.shared.providers.structured_llm import (
    StructuredLLMClient,
    StructuredLLMProvider,
    StructuredLLMResult,
)

__all__ = [
    "AudioResult",
    "FallbackStructuredLLMClient",
    "OpenAICompatibleChatProvider",
    "SarvamVoiceProvider",
    "StructuredLLMClient",
    "StructuredLLMProvider",
    "StructuredLLMResult",
    "Transcript",
    "VoiceProvider",
]
