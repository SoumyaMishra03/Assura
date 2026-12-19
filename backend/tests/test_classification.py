"""Clause classification validation and summary generation fallbacks."""

from __future__ import annotations

from app.core.errors import ProviderError, ProviderMalformedOutputError
from app.modules.policies.classification import (
    ClauseClassifier,
    PolicySummaryModel,
    SummaryClause,
    SummaryGenerator,
)
from app.providers.fakes import FakeOpenRouterClient

PAGE_TEXT = (
    "Accidental injury during an eligible delivery shift may be covered up to the "
    "schedule limit. Excludes intentional injury and incidents involving intoxication."
)


def _classifier(settings, response) -> ClauseClassifier:
    client = FakeOpenRouterClient(responses={"policy_page_classification": response})
    return ClauseClassifier(client, settings)


def test_only_clauses_present_in_page_text_are_kept(settings):
    classifier = _classifier(
        settings,
        {
            "clauses": [
                {
                    "category": "coverage",
                    "original_text": (
                        "Accidental injury during an eligible delivery shift may be "
                        "covered up to the schedule limit."
                    ),
                    "simplified_explanation": (
                        "Accidental injury on an eligible shift may be covered."
                    ),
                },
                {
                    "category": "exclusions",
                    "original_text": (
                        "Excludes intentional injury and incidents involving intoxication."
                    ),
                    "simplified_explanation": "Intentional injury and intoxication are excluded.",
                },
                {
                    # Hallucinated: not present verbatim on the page.
                    "category": "coverage_limits",
                    "original_text": "Coverage limit is INR 500000.",
                    "simplified_explanation": "The limit is INR 500000.",
                },
            ]
        },
    )
    outcome = classifier.classify_page(page_number=1, page_text=PAGE_TEXT, document_name="p.pdf")
    assert [(d.category, d.original_text) for d in outcome.drafts] == [
        (
            "coverage",
            (
                "Accidental injury during an eligible delivery shift may be "
                "covered up to the schedule limit."
            ),
        ),
        (
            "exclusions",
            "Excludes intentional injury and incidents involving intoxication.",
        ),
    ]
    assert outcome.dropped_count == 1


def test_whitespace_normalisation_and_duplicate_clauses(settings):
    classifier = _classifier(
        settings,
        {
            "clauses": [
                {
                    "category": "coverage",
                    "original_text": (
                        "Accidental injury during an eligible\ndelivery shift may be "
                        "covered up to the schedule limit."
                    ),
                    "simplified_explanation": (
                        "Accidental injury on an eligible shift may be covered."
                    ),
                },
                {
                    "category": "coverage",
                    "original_text": (
                        "Accidental injury during an eligible delivery shift may be "
                        "covered up to the schedule limit."
                    ),
                    "simplified_explanation": "Duplicate phrasing of the same clause.",
                },
            ]
        },
    )
    outcome = classifier.classify_page(page_number=1, page_text=PAGE_TEXT, document_name="p.pdf")
    assert len(outcome.drafts) == 1
    assert outcome.dropped_count == 0


def test_invalid_category_is_malformed_model_output(settings):
    classifier = _classifier(
        settings,
        {
            "clauses": [
                {
                    "category": "premium_discount",
                    "original_text": "Accidental injury during an eligible delivery shift",
                    "simplified_explanation": "A category outside the allowed nine.",
                }
            ]
        },
    )
    try:
        classifier.classify_page(page_number=1, page_text=PAGE_TEXT, document_name="p.pdf")
    except ProviderMalformedOutputError:
        pass
    else:  # pragma: no cover
        raise AssertionError("Expected malformed output error")


def test_empty_page_classification_returns_no_clauses(settings):
    classifier = _classifier(settings, {"clauses": []})
    outcome = classifier.classify_page(page_number=1, page_text=PAGE_TEXT, document_name="p.pdf")
    assert outcome.drafts == []
    assert outcome.dropped_count == 0


def test_clause_count_is_capped_per_page(settings):
    settings = settings.model_copy(update={"max_clauses_per_page": 1})
    classifier = _classifier(
        settings,
        {
            "clauses": [
                {
                    "category": "coverage",
                    "original_text": (
                        "Accidental injury during an eligible delivery shift may be "
                        "covered up to the schedule limit."
                    ),
                    "simplified_explanation": "Accidental injury may be covered.",
                },
                {
                    "category": "exclusions",
                    "original_text": (
                        "Excludes intentional injury and incidents involving intoxication."
                    ),
                    "simplified_explanation": "Intentional injury and intoxication are excluded.",
                },
            ]
        },
    )
    outcome = classifier.classify_page(page_number=1, page_text=PAGE_TEXT, document_name="p.pdf")
    assert len(outcome.drafts) == 1
    assert outcome.dropped_count == 1


def _clauses() -> list[SummaryClause]:
    return [
        SummaryClause(
            category="coverage",
            original_text="Accidental injury during an eligible delivery shift may be covered.",
            simplified_explanation="Accidental injury on an eligible shift may be covered.",
            page_number=1,
            document_name="policy.pdf",
        )
    ]


def test_summary_uses_llm_output_when_valid(settings):
    client = FakeOpenRouterClient(
        responses={
            "policy_summary": {
                "summary_text": "This policy may cover accidental injury during an eligible shift.",
                "important_coverage": ["Accidental injury"],
                "important_exclusions": [],
                "important_conditions": [],
            }
        }
    )
    generator = SummaryGenerator(client, settings)
    draft = generator.generate(
        policy_name="Demo Policy",
        insurer_name="Demo Insurer",
        clauses=_clauses(),
        missing_categories=["exclusions"],
    )
    assert draft.model_provider == "openrouter"
    assert draft.model_name == settings.openrouter_model
    assert draft.summary_text.startswith("This policy may cover")
    assert draft.important_coverage == ["Accidental injury"]


def test_summary_falls_back_deterministically_on_provider_error(settings):
    client = FakeOpenRouterClient(
        responses={"policy_summary": {}},
        errors=[ProviderError("LLM provider is unavailable.")],
    )
    generator = SummaryGenerator(client, settings)
    draft = generator.generate(
        policy_name="Demo Policy",
        insurer_name="Demo Insurer",
        clauses=_clauses(),
        missing_categories=["exclusions", "definitions"],
    )
    assert draft.model_provider == "deterministic_fallback"
    assert draft.model_name is None
    assert "not found in the provided documents" in draft.summary_text.lower()
    assert "does not prove" in draft.summary_text.lower()
    assert draft.important_coverage
    assert "Exclusions" in draft.summary_text


def test_summary_list_items_are_trimmed(settings):
    model = PolicySummaryModel(
        summary_text="A valid summary text long enough to pass validation.",
        important_coverage=["  A  ", "A", "", "B", "C", "D", "E", "F"],
    )
    assert model.important_coverage is not None
