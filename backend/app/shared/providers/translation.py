"""Provider-neutral interface for short text translations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

MAX_TRANSLATION_CHARACTERS = 2000


@dataclass(frozen=True, slots=True)
class TranslationResult:
    translated_text: str
    source_language_code: str
    target_language_code: str


class TextTranslationProvider(Protocol):
    """Translate bounded text between locales supported by the application."""

    def translate(
        self,
        text: str,
        *,
        source_language_code: str,
        target_language_code: str,
    ) -> TranslationResult: ...
