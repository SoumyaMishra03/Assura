"""Typed voice-language catalog response models."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.shared.providers.translation import MAX_TRANSLATION_CHARACTERS


class VoiceLanguageOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    label: str
    speech_input: bool
    translation: bool
    speech_output: bool


class VoiceLanguageCatalogOut(BaseModel):
    languages: list[VoiceLanguageOut]


class TranslationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_TRANSLATION_CHARACTERS)
    source_language_code: str = Field(min_length=2, max_length=16)
    target_language_code: str = Field(min_length=2, max_length=16)

    @field_validator("text")
    @classmethod
    def _reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Translation text must not be empty.")
        return value


class TranslationOut(BaseModel):
    translated_text: str
    source_language_code: str
    target_language_code: str
