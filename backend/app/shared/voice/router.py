"""Shared Sarvam-backed voice endpoints (no direct provider calls elsewhere)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.shared.core.config import Settings
from app.shared.core.errors import FileTooLargeError, ValidationAppError
from app.shared.deps import (
    DbSession,
    RiderHeader,
    get_settings_dep,
    get_text_translation_provider,
)
from app.shared.files import clean_filename
from app.shared.providers.sarvam import VoiceProvider
from app.shared.providers.translation import TextTranslationProvider
from app.shared.voice.languages import SUPPORTED_VOICE_LANGUAGES, supports_translation
from app.shared.voice.schemas import (
    TranslationIn,
    TranslationOut,
    VoiceLanguageCatalogOut,
)

router = APIRouter(prefix="/voice", tags=["voice"])


class TranscriptionOut(BaseModel):
    text: str
    language_code: str
    confidence: float | None
    provider: str


class SynthesisIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=2000)
    language_code: str = Field(default="en-IN", min_length=2, max_length=16)
    speaker: str | None = Field(default=None, max_length=64)


def get_voice_provider(request: Request) -> VoiceProvider:
    return request.app.state.voice_provider


@router.get("/languages", response_model=VoiceLanguageCatalogOut)
def get_voice_languages(_rider: RiderHeader) -> VoiceLanguageCatalogOut:
    return VoiceLanguageCatalogOut(languages=list(SUPPORTED_VOICE_LANGUAGES))


@router.post("/translations", response_model=TranslationOut)
async def translate_text(
    payload: TranslationIn,
    _rider: RiderHeader,
    provider: Annotated[TextTranslationProvider, Depends(get_text_translation_provider)],
) -> TranslationOut:
    if not supports_translation(payload.source_language_code) or not supports_translation(
        payload.target_language_code
    ):
        raise ValidationAppError(
            "Translation language is not supported.",
            code="unsupported_translation_language",
        )
    result = await run_in_threadpool(
        provider.translate,
        payload.text,
        source_language_code=payload.source_language_code,
        target_language_code=payload.target_language_code,
    )
    return TranslationOut(
        translated_text=result.translated_text,
        source_language_code=result.source_language_code,
        target_language_code=result.target_language_code,
    )


@router.post("/transcriptions", response_model=TranscriptionOut)
async def transcribe_audio(
    file: Annotated[UploadFile, File()],
    _rider: RiderHeader,
    session: DbSession,
    provider: Annotated[VoiceProvider, Depends(get_voice_provider)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    language: Annotated[str, Form()] = "en-IN",
) -> TranscriptionOut:
    del session  # voice endpoints do not persist session records yet
    data = await file.read(settings.max_upload_bytes + 1)
    await file.close()
    if len(data) > settings.max_upload_bytes:
        raise FileTooLargeError("Audio upload exceeds the configured size limit.")
    if not data:
        raise ValidationAppError("Audio file is empty.", code="empty_file")

    transcript = await run_in_threadpool(
        provider.transcribe,
        data,
        language,
        filename=clean_filename(file.filename),
    )
    return TranscriptionOut(
        text=transcript.text,
        language_code=transcript.language_code,
        confidence=transcript.confidence,
        provider=transcript.provider,
    )


@router.post("/syntheses")
async def synthesize_speech(
    payload: SynthesisIn,
    _rider: RiderHeader,
    provider: Annotated[VoiceProvider, Depends(get_voice_provider)],
) -> Response:
    audio = await run_in_threadpool(
        provider.synthesize,
        payload.text,
        payload.language_code,
        payload.speaker,
    )
    return Response(content=audio.audio, media_type=audio.mime_type)
