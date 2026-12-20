"""Canonical locale capabilities for shared voice workflows."""

from app.shared.voice.schemas import VoiceLanguageOut

SUPPORTED_VOICE_LANGUAGES = (
    VoiceLanguageOut(
        code="en-IN",
        label="English (India)",
        speech_input=True,
        translation=True,
        speech_output=True,
    ),
    VoiceLanguageOut(
        code="hi-IN",
        label="Hindi",
        speech_input=True,
        translation=True,
        speech_output=True,
    ),
    VoiceLanguageOut(
        code="bn-IN",
        label="Bengali",
        speech_input=True,
        translation=True,
        speech_output=True,
    ),
    VoiceLanguageOut(
        code="kn-IN",
        label="Kannada",
        speech_input=True,
        translation=True,
        speech_output=True,
    ),
    VoiceLanguageOut(
        code="ta-IN",
        label="Tamil",
        speech_input=True,
        translation=True,
        speech_output=True,
    ),
    VoiceLanguageOut(
        code="te-IN",
        label="Telugu",
        speech_input=True,
        translation=True,
        speech_output=True,
    ),
)


def supports_translation(language_code: str) -> bool:
    return any(
        language.code == language_code and language.translation
        for language in SUPPORTED_VOICE_LANGUAGES
    )


def supports_speech_input(language_code: str) -> bool:
    return any(
        language.code == language_code and language.speech_input
        for language in SUPPORTED_VOICE_LANGUAGES
    )
