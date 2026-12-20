"""Page-level clause classification and rider-friendly policy summarisation.

The LLM only proposes structured output. Every clause is validated against the
source page text before it is persisted, so unsupported model claims are
dropped rather than stored as policy facts.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.component1.policies.categories import CATEGORIES, CATEGORY_LABELS, PolicyCategory
from app.shared.core.config import Settings
from app.shared.core.errors import ProviderError
from app.shared.providers.structured_llm import StructuredLLMClient

logger = logging.getLogger(__name__)


class ExtractedClauseModel(BaseModel):
    category: PolicyCategory
    original_text: str = Field(min_length=3, max_length=4000)
    simplified_explanation: str = Field(min_length=3, max_length=2000)


class PageClassificationModel(BaseModel):
    clauses: list[ExtractedClauseModel] = Field(default_factory=list)


class PolicySummaryModel(BaseModel):
    summary_text: str = Field(min_length=10, max_length=4000)
    important_coverage: list[str] = Field(default_factory=list)
    important_exclusions: list[str] = Field(default_factory=list)
    important_conditions: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class ClauseDraft:
    category: PolicyCategory
    original_text: str
    simplified_explanation: str


@dataclass(frozen=True)
class ClassificationOutcome:
    drafts: list[ClauseDraft] = field(default_factory=list)
    dropped_count: int = 0


@dataclass(frozen=True)
class SummaryClause:
    category: str
    original_text: str
    simplified_explanation: str
    page_number: int
    document_name: str


@dataclass(frozen=True)
class SummaryDraft:
    summary_text: str
    important_coverage: list[str]
    important_exclusions: list[str]
    important_conditions: list[str]
    model_provider: str
    model_name: str | None


_CATEGORY_LIST = ", ".join(f"{name} ({CATEGORY_LABELS[name]})" for name in CATEGORIES)

_CLASSIFY_INSTRUCTIONS = (
    "You extract insurance policy clauses from a single page of a policy document.\n"
    "Rules:\n"
    "1. Extract only clauses that are actually present in PAGE_TEXT. Do not infer, "
    "complete, or assume missing terms.\n"
    f"2. Return ONLY clauses for these nine categories: {_CATEGORY_LIST}.\n"
    "3. For each clause, copy original_text VERBATIM from PAGE_TEXT, keeping the exact "
    "wording (no paraphrasing, no ellipses).\n"
    "4. simplified_explanation is a short plain-language explanation of that same clause "
    "for a delivery rider. Do not add facts that are not in the clause.\n"
    "5. If a category is not present on this page, do not create a clause for it. If no "
    "clauses are present, return an empty list.\n"
    '6. Never claim coverage, approval, or that something is "not covered"; only describe '
    "what the page says.\n"
    "7. Return a single JSON object with shape:\n"
    '{"clauses": [{"category": "coverage", "original_text": "...", '
    '"simplified_explanation": "..."}]}\n'
)

_SUMMARY_INSTRUCTIONS = (
    "You write a concise plain-language summary of an insurance policy using ONLY the "
    "supplied extracted clauses.\n"
    "Rules:\n"
    "1. Use only facts stated in the clauses. Do not infer cover, eligibility, or approval.\n"
    "2. Keep the summary short (3-6 sentences) and rider-friendly.\n"
    "3. Categories listed in MISSING_CATEGORIES were not found in the provided documents. "
    "Mention that those topics were not found in the provided documents and that this does "
    "NOT prove they are absent from the policy.\n"
    "4. Never promise claim approval or say a claim will be covered.\n"
    "5. important_coverage, important_exclusions, and important_conditions are short lists "
    "of phrases taken from the clauses (max 5 items each).\n"
    "6. Return a single JSON object with shape:\n"
    '{"summary_text": "...", "important_coverage": ["..."], '
    '"important_exclusions": ["..."], "important_conditions": ["..."]}\n'
)


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


def _alnum_count(value: str) -> int:
    return sum(1 for ch in value if ch.isalnum())


def _trim_list(values: Sequence[str], *, limit: int = 5, max_len: int = 300) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        cleaned = " ".join(str(raw).split())[:max_len]
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
        if len(result) >= limit:
            break
    return result


class ClauseClassifier:
    def __init__(self, client: StructuredLLMClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    def classify_page(
        self,
        *,
        page_number: int,
        page_text: str,
        document_name: str,
    ) -> ClassificationOutcome:
        truncated = page_text[: self._settings.max_page_chars]
        payload = {
            "task": "policy_page_classification",
            "document_name": document_name,
            "page_number": page_number,
            "page_text": truncated,
        }
        result = self._client.generate_structured(
            task="policy_page_classification",
            instructions=_CLASSIFY_INSTRUCTIONS,
            payload=payload,
            response_model=PageClassificationModel,
        )
        response = result.value

        normalized_page = _norm(page_text)
        drafts: list[ClauseDraft] = []
        seen: set[tuple[str, str]] = set()
        dropped = 0

        for index, clause in enumerate(response.clauses):
            if len(drafts) >= self._settings.max_clauses_per_page:
                dropped += len(response.clauses) - index
                break
            original = " ".join(clause.original_text.split())
            explanation = " ".join(clause.simplified_explanation.split())
            if (
                clause.category not in CATEGORIES
                or _alnum_count(original) < 3
                or _norm(original) not in normalized_page
            ):
                dropped += 1
                continue
            key = (clause.category, _norm(original))
            if key in seen:
                continue
            seen.add(key)
            drafts.append(
                ClauseDraft(
                    category=clause.category,
                    original_text=original[:4000],
                    simplified_explanation=explanation[:2000],
                )
            )

        if dropped:
            logger.info(
                "policy_clauses_dropped",
                extra={"page_number": page_number, "dropped_count": dropped},
            )
        return ClassificationOutcome(drafts=drafts, dropped_count=dropped)


class SummaryGenerator:
    def __init__(self, client: StructuredLLMClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    def generate(
        self,
        *,
        policy_name: str,
        insurer_name: str,
        clauses: Sequence[SummaryClause],
        missing_categories: Sequence[PolicyCategory],
    ) -> SummaryDraft:
        payload = {
            "task": "policy_summary",
            "policy_name": policy_name,
            "insurer_name": insurer_name,
            "missing_categories": [CATEGORY_LABELS.get(c, c) for c in missing_categories],
            "clauses": [
                {
                    "category": clause.category,
                    "original_text": clause.original_text[:1500],
                    "simplified_explanation": clause.simplified_explanation[:800],
                    "document_name": clause.document_name,
                    "page_number": clause.page_number,
                }
                for clause in clauses[: self._settings.max_summary_clauses]
            ],
        }
        try:
            result = self._client.generate_structured(
                task="policy_summary",
                instructions=_SUMMARY_INSTRUCTIONS,
                payload=payload,
                response_model=PolicySummaryModel,
            )
        except ProviderError as exc:
            logger.warning(
                "policy_summary_fallback",
                extra={"reason": exc.code},
            )
            return self._fallback(
                clauses=clauses,
                missing_categories=missing_categories,
            )

        response = result.value
        summary_text = " ".join(response.summary_text.split())[:4000]
        if not summary_text:
            return self._fallback(clauses=clauses, missing_categories=missing_categories)
        return SummaryDraft(
            summary_text=summary_text,
            important_coverage=_trim_list(response.important_coverage),
            important_exclusions=_trim_list(response.important_exclusions),
            important_conditions=_trim_list(response.important_conditions),
            model_provider=result.provider,
            model_name=result.model,
        )

    def _fallback(
        self,
        *,
        clauses: Sequence[SummaryClause],
        missing_categories: Sequence[PolicyCategory],
    ) -> SummaryDraft:
        by_category: dict[str, list[SummaryClause]] = {}
        for clause in clauses:
            by_category.setdefault(clause.category, []).append(clause)

        coverage = _trim_list([c.simplified_explanation for c in by_category.get("coverage", [])])
        exclusions_list = _trim_list(
            [c.simplified_explanation for c in by_category.get("exclusions", [])]
        )
        conditions = _trim_list(
            [
                c.simplified_explanation
                for category in ("claim_conditions", "waiting_periods")
                for c in by_category.get(category, [])
            ]
        )

        sentences = [f"This summary was generated from {len(clauses)} extracted policy clause(s)."]
        if coverage:
            sentences.append("Coverage mentioned: " + " ".join(coverage[:3]))
        if exclusions_list:
            sentences.append("Exclusions mentioned: " + " ".join(exclusions_list[:3]))
        if conditions:
            sentences.append("Conditions mentioned: " + " ".join(conditions[:3]))
        if missing_categories:
            labels = [CATEGORY_LABELS[c] for c in missing_categories if c in CATEGORY_LABELS]
            sentences.append(
                "The following categories were not found in the provided documents: "
                + ", ".join(labels)
                + ". This does not prove those terms are absent from the full policy."
            )
        sentences.append(
            "This is an AI-generated explanation of the provided text, not legal or "
            "insurance advice; verify against the original documents."
        )
        return SummaryDraft(
            summary_text=" ".join(sentences)[:4000],
            important_coverage=coverage,
            important_exclusions=exclusions_list,
            important_conditions=conditions,
            model_provider="deterministic_fallback",
            model_name=None,
        )
