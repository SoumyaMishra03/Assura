from app.shared.voice.languages import SUPPORTED_VOICE_LANGUAGES


def test_voice_language_catalog_has_confirmed_locales_and_capabilities():
    languages = [language.model_dump(mode="json") for language in SUPPORTED_VOICE_LANGUAGES]

    assert languages == [
        {
            "code": "en-IN",
            "label": "English (India)",
            "speech_input": True,
            "translation": True,
            "speech_output": True,
        },
        {
            "code": "hi-IN",
            "label": "Hindi",
            "speech_input": True,
            "translation": True,
            "speech_output": True,
        },
        {
            "code": "bn-IN",
            "label": "Bengali",
            "speech_input": True,
            "translation": True,
            "speech_output": True,
        },
        {
            "code": "kn-IN",
            "label": "Kannada",
            "speech_input": True,
            "translation": True,
            "speech_output": True,
        },
        {
            "code": "ta-IN",
            "label": "Tamil",
            "speech_input": True,
            "translation": True,
            "speech_output": True,
        },
        {
            "code": "te-IN",
            "label": "Telugu",
            "speech_input": True,
            "translation": True,
            "speech_output": True,
        },
    ]
