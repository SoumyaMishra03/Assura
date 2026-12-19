"""Policy identity extraction and grouping evidence rules."""

from __future__ import annotations

from app.modules.policies.identity import PageText, RegexPolicyIdentityExtractor


def test_explicit_fields_are_extracted_with_source_page():
    extractor = RegexPolicyIdentityExtractor()
    identity = extractor.extract(
        [
            PageText(1, "Some cover page with no fields."),
            PageText(
                2,
                "Policy Number: DEMO-POL-ARJ-001\n"
                "Insurer: Demo General Insurance\n"
                "Policyholder Name: Arjun Kumar\n"
                "Policy Name: Rider Accident Basic\n",
            ),
        ]
    )
    assert identity.policy_number == "DEMO-POL-ARJ-001"
    assert identity.insurer_name == "Demo General Insurance"
    assert identity.policyholder_name == "Arjun Kumar"
    assert identity.policy_name == "Rider Accident Basic"
    assert identity.source_page == 2
    assert identity.confidence == 1.0
    assert identity.is_groupable is True


def test_missing_fields_are_never_fabricated():
    extractor = RegexPolicyIdentityExtractor()
    identity = extractor.extract(
        [PageText(1, "This page mentions insurance but has no labelled identity fields.")]
    )
    assert identity.policy_number is None
    assert identity.insurer_name is None
    assert identity.policyholder_name is None
    assert identity.policy_name is None
    assert identity.confidence == 0.0
    assert identity.is_groupable is False


def test_placeholder_values_are_rejected():
    extractor = RegexPolicyIdentityExtractor()
    identity = extractor.extract(
        [
            PageText(
                1,
                "Policy Number: XXXX-0000\nInsurer: Unknown\nPolicyholder Name: Not Available\n",
            )
        ]
    )
    assert identity.policy_number is None
    assert identity.insurer_name is None
    assert identity.policyholder_name is None
    assert identity.confidence == 0.0


def test_partial_identity_is_not_groupable():
    extractor = RegexPolicyIdentityExtractor()
    identity = extractor.extract([PageText(1, "Policy Number: DEMO-ONLY-NUMBER")])
    assert identity.policy_number == "DEMO-ONLY-NUMBER"
    assert identity.insurer_name is None
    assert identity.is_groupable is False
    assert 0 < identity.confidence < 1
