"""Shared provider adapters (OpenRouter, Sarvam) and injectable fakes."""

from app.providers.openrouter import HttpOpenRouterClient, OpenRouterClient
from app.providers.sarvam import AudioResult, SarvamVoiceProvider, Transcript, VoiceProvider

__all__ = [
    "AudioResult",
    "HttpOpenRouterClient",
    "OpenRouterClient",
    "SarvamVoiceProvider",
    "Transcript",
    "VoiceProvider",
]
