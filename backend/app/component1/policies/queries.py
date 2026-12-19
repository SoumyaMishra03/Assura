"""Read/update application services for policies and behaviour profiles."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.component1.policies.categories import CATEGORIES, CATEGORY_LABELS, MISSING_CATEGORY_NOTE
from app.component1.policies.models import PolicyCategoryStatus, RiderBehaviorProfile, RiderPolicy
from app.component1.policies.repository import PolicyRepository
from app.component1.policies.schemas import (
    BehaviorOut,
    BehaviorUpsertIn,
    CategoryStatusOut,
    ClauseOut,
    ClauseSourceOut,
    DocumentStatusOut,
    PolicyDetailOut,
    PolicyDocumentRefOut,
    PolicyListItemOut,
    PolicyListOut,
    PolicySummaryOut,
    PolicyUpdateIn,
)
from app.shared.core.errors import ConflictError, NotFoundError
from app.shared.core.time import utcnow

TRACEABILITY_DISCLAIMER = (
    "Plain-language explanations are AI-generated from the provided documents and are not "
    "legal or insurance advice. 'Not found in provided documents' means the term was not "
    "found in the uploaded files; it does not mean the policy excludes it. Verify every "
    "detail against the original policy documents."
)
SUMMARY_DISCLAIMER = (
    "AI-generated summary based only on clauses extracted from the provided documents; "
    "verify against the original policy documents. This is not legal or insurance advice."
)
BEHAVIOR_NOTICE = (
    "Behaviour values are used only for prototype ranking and remain attributed to the "
    "stated profile source and observation window."
)


class PolicyQueryService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = PolicyRepository(session)

    # Documents -------------------------------------------------------------
    def get_document_status(self, *, document_id: UUID, rider_id: UUID) -> DocumentStatusOut:
        document = self.repo.get_document(document_id, rider_id)
        page_count, methods = self.repo.document_page_summary(document.id)
        return DocumentStatusOut(
            document_id=document.id,
            rider_id=document.rider_id,
            policy_id=document.rider_policy_id,
            document_name=document.document_name,
            original_filename=document.original_filename,
            detected_format=document.detected_format,
            mime_type=document.mime_type,
            status=document.document_status,
            page_count=page_count,
            extraction_methods=methods,
            processing_error=document.processing_error,
            processing_attempts=document.processing_attempts,
            uploaded_at=document.uploaded_at,
            processing_started_at=document.processing_started_at,
            processing_completed_at=document.processing_completed_at,
        )

    # Policies --------------------------------------------------------------
    def list_policies(self, *, rider_id: UUID, limit: int, offset: int) -> PolicyListOut:
        self.repo.get_rider_or_404(rider_id)
        policies, total = self.repo.list_policies(rider_id, limit=limit, offset=offset)
        clause_counts = self.repo.count_clauses_by_policy([policy.id for policy in policies])
        items = [self._list_item(policy, clause_counts.get(policy.id, 0)) for policy in policies]
        return PolicyListOut(
            rider_id=rider_id, total=total, limit=limit, offset=offset, items=items
        )

    def _list_item(self, policy: RiderPolicy, clause_count: int) -> PolicyListItemOut:
        statuses = {row.category: row for row in policy.category_statuses}
        coverage = {
            category: bool(statuses[category].found_in_documents) if category in statuses else False
            for category in CATEGORIES
        }
        summary_preview = None
        if policy.summary is not None:
            text = " ".join(policy.summary.summary_text.split())
            summary_preview = text[:240] + ("..." if len(text) > 240 else "")
        return PolicyListItemOut(
            policy_id=policy.id,
            policy_number=policy.policy_number,
            insurer_name=policy.insurer_name,
            policy_name=policy.policy_name,
            policyholder_name=policy.policyholder_name,
            status=policy.status,
            start_date=policy.start_date,
            end_date=policy.end_date,
            document_count=len(policy.documents),
            clause_count=clause_count,
            categories_found=sum(1 for value in coverage.values() if value),
            categories_total=len(CATEGORIES),
            category_coverage=coverage,
            summary_preview=summary_preview,
        )

    def get_policy_detail(self, *, policy_id: UUID, rider_id: UUID) -> PolicyDetailOut:
        policy = self.repo.get_policy(policy_id, rider_id, detail=True)
        return self._detail(policy)

    def _detail(self, policy: RiderPolicy) -> PolicyDetailOut:
        clauses = sorted(
            policy.clauses,
            key=lambda clause: (
                CATEGORIES.index(clause.category) if clause.category in CATEGORIES else 99,
                clause.page.document.document_name if clause.page and clause.page.document else "",
                clause.page.page_number if clause.page else 0,
                str(clause.id),
            ),
        )
        counts = Counter(clause.category for clause in clauses)
        statuses: dict[str, PolicyCategoryStatus] = {
            row.category: row for row in policy.category_statuses
        }

        category_status: list[CategoryStatusOut] = []
        for category in CATEGORIES:
            row = statuses.get(category)
            count = counts.get(category, 0)
            found = row.found_in_documents if row is not None else count > 0
            note = (
                row.status_note
                if row is not None
                else (MISSING_CATEGORY_NOTE if count == 0 else "Found in provided documents")
            )
            if not found:
                note = MISSING_CATEGORY_NOTE
            category_status.append(
                CategoryStatusOut(
                    category=category,
                    label=CATEGORY_LABELS[category],
                    found_in_documents=found,
                    status_note=note,
                    clause_count=count,
                )
            )

        clause_out: list[ClauseOut] = []
        for clause in clauses:
            page = clause.page
            document = page.document if page is not None else None
            clause_out.append(
                ClauseOut(
                    clause_id=clause.id,
                    category=clause.category,
                    original_text=clause.original_text,
                    simplified_explanation=clause.simplified_explanation,
                    source=ClauseSourceOut(
                        document_id=document.id if document else clause.page.document_id,
                        document_name=document.document_name if document else "Unknown document",
                        page_number=page.page_number if page else 0,
                        extraction_method=page.extraction_method if page else "manual_demo",
                        extraction_confidence=(
                            float(page.extraction_confidence)
                            if page and page.extraction_confidence is not None
                            else None
                        ),
                    ),
                )
            )

        summary_out = None
        if policy.summary is not None:
            summary = policy.summary
            summary_out = PolicySummaryOut(
                summary_text=summary.summary_text,
                important_coverage=list(summary.important_coverage or []),
                important_exclusions=list(summary.important_exclusions or []),
                important_conditions=list(summary.important_conditions or []),
                model_provider=summary.model_provider,
                model_name=summary.model_name,
                generated_at=summary.generated_at,
                disclaimer=SUMMARY_DISCLAIMER,
            )

        documents = [
            PolicyDocumentRefOut(
                document_id=document.id,
                document_name=document.document_name,
                original_filename=document.original_filename,
                detected_format=document.detected_format,
                status=document.document_status,
                uploaded_at=document.uploaded_at,
            )
            for document in sorted(policy.documents, key=lambda doc: doc.uploaded_at)
        ]

        return PolicyDetailOut(
            policy_id=policy.id,
            rider_id=policy.rider_id,
            policy_number=policy.policy_number,
            insurer_name=policy.insurer_name,
            policy_name=policy.policy_name,
            policyholder_name=policy.policyholder_name,
            status=policy.status,
            start_date=policy.start_date,
            end_date=policy.end_date,
            premium_amount_inr=(
                float(policy.premium_amount_inr) if policy.premium_amount_inr is not None else None
            ),
            category_status=category_status,
            clauses=clause_out,
            summary=summary_out,
            documents=documents,
            disclaimer=TRACEABILITY_DISCLAIMER,
        )

    def update_policy_identity(
        self, *, policy_id: UUID, rider_id: UUID, payload: PolicyUpdateIn
    ) -> PolicyDetailOut:
        policy = self.repo.get_policy(policy_id, rider_id)
        fields = payload.model_fields_set

        if "policy_number" in fields and payload.policy_number is not None:
            new_number = payload.policy_number
            if new_number != policy.policy_number:
                conflict = self.repo.get_policy_by_number(rider_id, new_number)
                if conflict is not None and conflict.id != policy.id:
                    raise ConflictError(
                        "Another policy for this rider already uses that policy number.",
                        code="policy_number_conflict",
                    )
                policy.policy_number = new_number
        if "insurer_name" in fields and payload.insurer_name is not None:
            policy.insurer_name = payload.insurer_name
        if "policy_name" in fields and payload.policy_name is not None:
            policy.policy_name = payload.policy_name
        if "policyholder_name" in fields and payload.policyholder_name is not None:
            policy.policyholder_name = payload.policyholder_name
        if "status" in fields and payload.status is not None:
            policy.status = payload.status
        if "start_date" in fields:
            policy.start_date = payload.start_date
        if "end_date" in fields:
            policy.end_date = payload.end_date

        if (
            policy.start_date is not None
            and policy.end_date is not None
            and policy.end_date < policy.start_date
        ):
            raise ConflictError(
                "Policy end date must not be before start date.",
                code="invalid_policy_dates",
            )

        self.session.commit()
        return self.get_policy_detail(policy_id=policy.id, rider_id=rider_id)

    # Behaviour -------------------------------------------------------------
    def upsert_behavior(self, *, rider_id: UUID, payload: BehaviorUpsertIn) -> BehaviorOut:
        self.repo.get_rider_or_404(rider_id)
        profile = self.session.get(RiderBehaviorProfile, rider_id)
        if profile is None:
            profile = RiderBehaviorProfile(rider_id=rider_id)
            self.session.add(profile)

        profile.observation_days = payload.observation_days
        profile.average_shift_hours = Decimal(str(payload.average_shift_hours))
        profile.night_shift_pct = Decimal(str(payload.night_shift_pct))
        profile.rainy_shift_pct = Decimal(str(payload.rainy_shift_pct))
        profile.high_risk_area_shift_pct = Decimal(str(payload.high_risk_area_shift_pct))
        profile.monthly_bandh_exposure = payload.monthly_bandh_exposure
        profile.profile_source = payload.profile_source
        profile.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(profile)
        return self._behavior_out(profile)

    def get_behavior(self, *, rider_id: UUID) -> BehaviorOut:
        self.repo.get_rider_or_404(rider_id)
        profile = self.repo.get_behavior(rider_id)
        if profile is None:
            raise NotFoundError(
                "No behaviour profile has been recorded for this rider.",
                code="behavior_profile_not_found",
            )
        return self._behavior_out(profile)

    @staticmethod
    def _behavior_out(profile: RiderBehaviorProfile) -> BehaviorOut:
        return BehaviorOut(
            rider_id=profile.rider_id,
            observation_days=profile.observation_days,
            average_shift_hours=float(profile.average_shift_hours or 0),
            night_shift_pct=float(profile.night_shift_pct or 0),
            rainy_shift_pct=float(profile.rainy_shift_pct or 0),
            high_risk_area_shift_pct=float(profile.high_risk_area_shift_pct or 0),
            monthly_bandh_exposure=profile.monthly_bandh_exposure,
            profile_source=profile.profile_source,
            updated_at=profile.updated_at,
            data_notice=BEHAVIOR_NOTICE,
        )
