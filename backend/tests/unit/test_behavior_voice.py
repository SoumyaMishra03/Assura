from __future__ import annotations

import pytest
from app.component1.policies.behavior_voice import BehaviorVoiceDraftService
from app.shared.core.errors import ProviderError, ValidationAppError
from app.shared.providers.fakes import FakeStructuredLLMClient
from app.shared.providers.translation import TranslationResult


class FakeTranslator:
    def __init__(self, translated_text: str = "I work eight hours a day.") -> None:
        self.translated_text = translated_text
        self.calls: list[tuple[str, str, str]] = []

    def translate(
        self,
        text: str,
        *,
        source_language_code: str,
        target_language_code: str,
    ) -> TranslationResult:
        self.calls.append((text, source_language_code, target_language_code))
        return TranslationResult(
            translated_text=self.translated_text,
            source_language_code=source_language_code,
            target_language_code=target_language_code,
        )


def test_behavior_draft_translates_then_extracts_only_explicit_values(caplog):
    transcript = "मैं रोज़ आठ घंटे काम करता हूँ।"
    translator = FakeTranslator("I work eight hours a day and work two rainy days each month.")
    llm = FakeStructuredLLMClient(
        responses={
            "behavior_profile_voice_extraction": {
                "observation_days": 30,
                "average_shift_hours": 8,
                "night_shift_pct": None,
                "rainy_shift_pct": 20,
                "high_risk_area_shift_pct": None,
                "monthly_bandh_exposure": 2,
            }
        }
    )
    service = BehaviorVoiceDraftService(translator=translator, llm_client=llm)

    draft = service.create_draft(transcript, language_code="hi-IN")

    assert translator.calls == [(transcript, "hi-IN", "en-IN")]
    assert llm.calls == [
        (
            "behavior_profile_voice_extraction",
            {
                "transcript": "I work eight hours a day and work two rainy days each month.",
                "source_language_code": "hi-IN",
            },
        )
    ]
    assert draft.observation_days == 30
    assert draft.average_shift_hours == 8
    assert draft.night_shift_pct is None
    assert draft.rainy_shift_pct == 20
    assert draft.high_risk_area_shift_pct is None
    assert draft.monthly_bandh_exposure == 2
    assert draft.missing_fields == ["night_shift_pct", "high_risk_area_shift_pct"]
    assert transcript not in caplog.text


def test_behavior_draft_turns_out_of_range_values_into_missing_fields():
    translator = FakeTranslator()
    llm = FakeStructuredLLMClient(
        responses={
            "behavior_profile_voice_extraction": {
                "observation_days": 30,
                "average_shift_hours": 25,
                "night_shift_pct": 130,
                "rainy_shift_pct": 50,
                "high_risk_area_shift_pct": None,
                "monthly_bandh_exposure": 40,
            }
        }
    )
    service = BehaviorVoiceDraftService(translator=translator, llm_client=llm)

    draft = service.create_draft("Some work details.", language_code="en-IN")

    assert draft.observation_days == 30
    assert draft.average_shift_hours is None
    assert draft.night_shift_pct is None
    assert draft.rainy_shift_pct == 50
    assert draft.high_risk_area_shift_pct is None
    assert draft.monthly_bandh_exposure is None
    assert draft.missing_fields == [
        "average_shift_hours",
        "night_shift_pct",
        "high_risk_area_shift_pct",
        "monthly_bandh_exposure",
    ]


def test_behavior_draft_rejects_unsupported_language_before_translation():
    translator = FakeTranslator()
    llm = FakeStructuredLLMClient(default={})
    service = BehaviorVoiceDraftService(translator=translator, llm_client=llm)

    with pytest.raises(ValidationAppError) as exc_info:
        service.create_draft("Some work details.", language_code="fr-FR")

    assert exc_info.value.code == "unsupported_speech_language"
    assert translator.calls == []
    assert llm.calls == []


def test_behavior_draft_stops_if_translation_fails():
    translator = FakeTranslator()
    translator.translate = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        ProviderError("Translation unavailable.")
    )
    llm = FakeStructuredLLMClient(default={})
    service = BehaviorVoiceDraftService(translator=translator, llm_client=llm)

    with pytest.raises(ProviderError):
        service.create_draft("Some work details.", language_code="hi-IN")

    assert llm.calls == []
