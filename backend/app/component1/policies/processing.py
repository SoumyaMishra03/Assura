"""Background processing: extraction, policy grouping, classification, summary.

Transaction boundaries:
1. Claim the document (status ``extracting``) and commit.
2. Extract pages; replace stored pages, attach/create policy, status ``extracted``; commit.
3. Classify usable pages, replace clauses, refresh all nine category statuses,
   upsert summary, status ``classified``; commit.

A failure marks the document ``failed`` with a safe error message and never
leaves it marked ``complete``/``classified``.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.component1.policies.categories import CATEGORIES, category_status_note
from app.component1.policies.classification import (
    ClauseClassifier,
    SummaryClause,
    SummaryGenerator,
)
from app.component1.policies.extraction import (
    DocumentExtractor,
    ExtractionResult,
    is_usable_text,
)
from app.component1.policies.identity import PageText, PolicyIdentityExtractor
from app.component1.policies.models import (
    DocumentPage,
    PolicyCategoryStatus,
    PolicyClause,
    PolicyDocument,
    PolicySummary,
    RiderPolicy,
)
from app.shared.core.config import Settings
from app.shared.core.errors import AppError, ExtractionError
from app.shared.core.time import utcnow
from app.shared.db.models import Rider
from app.shared.jobs.base import PermanentJobError
from app.shared.storage.base import FileStorage

logger = logging.getLogger(__name__)

ALLOWED_PAGE_METHODS = {"native_pdf", "docx_parser", "ocr", "vision_ocr", "manual_demo"}
UNKNOWN_INSURER = "Unknown Insurer"
PENDING_POLICY_PREFIX = "Uploaded Policy - Classification Pending"


def _to_decimal_confidence(value: float | None) -> Decimal | None:
    if value is None:
        return None
    clamped = max(0.0, min(1.0, value))
    return Decimal(str(round(clamped, 3)))


class PolicyProcessingService:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        storage: FileStorage,
        extractor: DocumentExtractor,
        identity_extractor: PolicyIdentityExtractor,
        classifier: ClauseClassifier,
        summary_generator: SummaryGenerator,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._extractor = extractor
        self._identity = identity_extractor
        self._classifier = classifier
        self._summary = summary_generator
        self._settings = settings

    # Job entrypoint --------------------------------------------------------
    def job_handler(self) -> Callable[[dict], None]:
        def _handle(payload: dict) -> None:
            document_id = UUID(str(payload["document_id"]))
            self.process_document(document_id)

        return _handle

    def process_document(self, document_id: UUID) -> None:
        try:
            self._process(document_id)
        except PermanentJobError:
            raise
        except AppError as exc:
            self._record_failure(document_id, exc.message)
            if exc.retryable:
                raise
            raise PermanentJobError(exc.code) from exc
        except Exception as exc:
            logger.error(
                "policy_document_processing_unexpected_error",
                extra={
                    "document_id": str(document_id),
                    "error_type": type(exc).__name__,
                },
            )
            self._record_failure(document_id, "Unexpected processing error.")
            raise

    def _record_failure(self, document_id: UUID, message: str) -> None:
        try:
            with self._session_factory() as session:
                document = session.get(PolicyDocument, document_id)
                if document is None or document.document_status == "classified":
                    return
                document.document_status = "failed"
                document.processing_error = message[:1000]
                session.commit()
        except Exception as exc:
            logger.error(
                "policy_document_failure_record_failed",
                extra={
                    "document_id": str(document_id),
                    "error_type": type(exc).__name__,
                },
            )

    def _process(self, document_id: UUID) -> None:
        with self._session_factory() as session:
            document = session.get(PolicyDocument, document_id)
            if document is None:
                raise PermanentJobError("document_not_found")
            if document.document_status == "classified":
                return

            rider_id = document.rider_id
            storage_key = document.storage_key
            detected_format = document.detected_format
            document_name = document.document_name
            explicit_policy_id = document.rider_policy_id

            document.document_status = "extracting"
            document.processing_started_at = utcnow()
            document.processing_completed_at = None
            document.processing_error = None
            document.processing_attempts = (document.processing_attempts or 0) + 1
            session.commit()

            data = self._storage.read(storage_key)
            result: ExtractionResult = self._extractor.extract(data, detected_format)

            policy_id = self._store_pages_and_attach_policy(
                session=session,
                document=document,
                rider_id=rider_id,
                explicit_policy_id=explicit_policy_id,
                result=result,
            )
            self._classify_and_summarise(
                session=session,
                document=document,
                policy_id=policy_id,
                document_name=document_name,
            )

    # Phase 2 ---------------------------------------------------------------
    def _store_pages_and_attach_policy(
        self,
        *,
        session: Session,
        document: PolicyDocument,
        rider_id: UUID,
        explicit_policy_id: UUID | None,
        result: ExtractionResult,
    ) -> UUID:
        for page in result.pages:
            if page.method not in ALLOWED_PAGE_METHODS:
                raise ExtractionError(
                    "Unsupported extraction method reported.", code="invalid_extraction_method"
                )

        rider = session.get(Rider, rider_id)
        if rider is None:
            raise PermanentJobError("rider_not_found")

        session.execute(delete(DocumentPage).where(DocumentPage.document_id == document.id))
        session.flush()
        for page in result.pages:
            session.add(
                DocumentPage(
                    document_id=document.id,
                    page_number=page.page_number,
                    extraction_method=page.method,
                    extracted_text=page.text[: self._settings.max_page_chars],
                    extraction_confidence=_to_decimal_confidence(page.confidence),
                )
            )
        session.flush()

        policy: RiderPolicy | None = None
        if explicit_policy_id is not None:
            policy = session.get(RiderPolicy, explicit_policy_id)
            if policy is None or policy.rider_id != rider_id:
                raise PermanentJobError("policy_not_found")
        else:
            identity = self._identity.extract(
                [PageText(page_number=page.page_number, text=page.text) for page in result.pages]
            )
            if identity.policy_number:
                policy = session.scalar(
                    select(RiderPolicy).where(
                        RiderPolicy.rider_id == rider_id,
                        RiderPolicy.policy_number == identity.policy_number,
                    )
                )
            if policy is None:
                policy_number = identity.policy_number or f"PENDING-{document.id.hex[:12].upper()}"
                policy = RiderPolicy(
                    rider_id=rider_id,
                    policy_number=policy_number,
                    insurer_name=identity.insurer_name or UNKNOWN_INSURER,
                    policy_name=identity.policy_name or PENDING_POLICY_PREFIX,
                    policyholder_name=identity.policyholder_name or rider.full_name,
                    status="active" if identity.is_groupable else "pending_review",
                )
                session.add(policy)
                session.flush()
            else:
                # Only fill placeholder values; never overwrite confirmed fields.
                if policy.insurer_name == UNKNOWN_INSURER and identity.insurer_name:
                    policy.insurer_name = identity.insurer_name
                if policy.policy_name == PENDING_POLICY_PREFIX and identity.policy_name:
                    policy.policy_name = identity.policy_name
                if identity.policyholder_name and policy.policyholder_name == rider.full_name:
                    policy.policyholder_name = identity.policyholder_name
                if policy.status == "pending_review" and identity.is_groupable:
                    policy.status = "active"
            document.rider_policy_id = policy.id

        document.document_status = "extracted"
        session.commit()
        return policy.id

    # Phase 3 ---------------------------------------------------------------
    def _classify_and_summarise(
        self,
        *,
        session: Session,
        document: PolicyDocument,
        policy_id: UUID,
        document_name: str,
    ) -> None:
        pages = list(
            session.scalars(
                select(DocumentPage)
                .where(DocumentPage.document_id == document.id)
                .order_by(DocumentPage.page_number.asc())
            )
        )
        policy = session.get(RiderPolicy, policy_id)
        if policy is None:
            raise PermanentJobError("policy_not_found")

        # Re-classification is idempotent: replace this document's clauses.
        session.execute(
            delete(PolicyClause).where(
                PolicyClause.document_page_id.in_([page.id for page in pages])
            )
        )
        session.flush()

        classified_pages = 0
        skipped_pages = 0
        for page in pages:
            confidence = (
                float(page.extraction_confidence)
                if page.extraction_confidence is not None
                else None
            )
            if not is_usable_text(page.extracted_text, confidence, self._settings):
                skipped_pages += 1
                continue
            outcome = self._classifier.classify_page(
                page_number=page.page_number,
                page_text=page.extracted_text,
                document_name=document_name,
            )
            for draft in outcome.drafts:
                session.add(
                    PolicyClause(
                        rider_policy_id=policy.id,
                        document_page_id=page.id,
                        category=draft.category,
                        original_text=draft.original_text,
                        simplified_explanation=draft.simplified_explanation,
                    )
                )
            classified_pages += 1

        session.flush()
        self._refresh_category_status(session, policy.id)

        rows = session.execute(
            select(
                PolicyClause,
                DocumentPage.page_number,
                PolicyDocument.document_name,
            )
            .join(DocumentPage, PolicyClause.document_page_id == DocumentPage.id)
            .join(PolicyDocument, DocumentPage.document_id == PolicyDocument.id)
            .where(PolicyClause.rider_policy_id == policy.id)
            .order_by(PolicyClause.created_at.asc(), PolicyClause.id.asc())
        ).all()
        counts = Counter(clause.category for clause, _, _ in rows)
        missing_categories = [category for category in CATEGORIES if counts.get(category, 0) == 0]
        summary_clauses = [
            SummaryClause(
                category=clause.category,
                original_text=clause.original_text,
                simplified_explanation=clause.simplified_explanation,
                page_number=page_number,
                document_name=clause_document_name,
            )
            for clause, page_number, clause_document_name in rows
        ]
        summary_draft = self._summary.generate(
            policy_name=policy.policy_name,
            insurer_name=policy.insurer_name,
            clauses=summary_clauses,
            missing_categories=missing_categories,
        )
        self._upsert_summary(session, policy.id, summary_draft)

        document.document_status = "classified"
        document.processing_completed_at = utcnow()
        document.processing_error = None
        session.commit()
        logger.info(
            "policy_document_classified",
            extra={
                "document_id": str(document.id),
                "policy_id": str(policy.id),
                "classified_pages": classified_pages,
                "skipped_pages": skipped_pages,
                "clause_count": len(rows),
            },
        )

    @staticmethod
    def _refresh_category_status(session: Session, policy_id: UUID) -> None:
        counts = dict(
            session.execute(
                select(PolicyClause.category, func.count())
                .where(PolicyClause.rider_policy_id == policy_id)
                .group_by(PolicyClause.category)
            ).all()
        )
        existing = {
            row.category: row
            for row in session.scalars(
                select(PolicyCategoryStatus).where(
                    PolicyCategoryStatus.rider_policy_id == policy_id
                )
            )
        }
        for category in CATEGORIES:
            found, note = category_status_note(category, int(counts.get(category, 0)))
            row = existing.get(category)
            if row is None:
                session.add(
                    PolicyCategoryStatus(
                        rider_policy_id=policy_id,
                        category=category,
                        found_in_documents=found,
                        status_note=note,
                    )
                )
            else:
                row.found_in_documents = found
                row.status_note = note
        session.flush()

    @staticmethod
    def _upsert_summary(session: Session, policy_id: UUID, draft) -> None:
        existing = session.scalar(
            select(PolicySummary).where(PolicySummary.rider_policy_id == policy_id)
        )
        if existing is None:
            session.add(
                PolicySummary(
                    rider_policy_id=policy_id,
                    summary_text=draft.summary_text,
                    important_coverage=draft.important_coverage,
                    important_exclusions=draft.important_exclusions,
                    important_conditions=draft.important_conditions,
                    model_provider=draft.model_provider,
                    model_name=draft.model_name,
                )
            )
        else:
            existing.summary_text = draft.summary_text
            existing.important_coverage = draft.important_coverage
            existing.important_exclusions = draft.important_exclusions
            existing.important_conditions = draft.important_conditions
            existing.model_provider = draft.model_provider
            existing.model_name = draft.model_name
            existing.generated_at = utcnow()


__all__ = [
    "ALLOWED_PAGE_METHODS",
    "PENDING_POLICY_PREFIX",
    "UNKNOWN_INSURER",
    "PolicyProcessingService",
]
