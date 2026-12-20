"""Component 1 HTTP routes: document intake, policies, and behaviour profiles."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from app.component1.policies.behavior_voice import BehaviorVoiceDraftService
from app.component1.policies.dependencies import get_intake_service
from app.component1.policies.intake import PolicyIntakeService
from app.component1.policies.queries import PolicyQueryService
from app.component1.policies.schemas import (
    BehaviorOut,
    BehaviorUpsertIn,
    BehaviorVoiceDraftIn,
    BehaviorVoiceDraftOut,
    DocumentRetryOut,
    DocumentStatusOut,
    DocumentUploadOut,
    PolicyDetailOut,
    PolicyListOut,
    PolicyUpdateIn,
)
from app.shared.core.config import Settings
from app.shared.core.errors import ForbiddenError
from app.shared.deps import (
    DbSession,
    RiderHeader,
    ensure_rider_scope,
    get_local_llm_client,
    get_optional_rider_header,
    get_settings_dep,
    get_text_translation_provider,
)
from app.shared.providers.structured_llm import StructuredLLMClient
from app.shared.providers.translation import TextTranslationProvider

router = APIRouter(tags=["policies"])


@router.post(
    "/policies/documents",
    response_model=DocumentUploadOut,
    status_code=202,
    summary="Upload a policy document (PDF, DOCX, JPG/JPEG, PNG)",
)
async def upload_policy_document(
    response: Response,
    file: Annotated[UploadFile, File()],
    rider_id: Annotated[UUID, Form()],
    rider_header: Annotated[UUID | None, Depends(get_optional_rider_header)],
    session: DbSession,
    intake: Annotated[PolicyIntakeService, Depends(get_intake_service)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    document_name: Annotated[str | None, Form()] = None,
    rider_name: Annotated[str | None, Form()] = None,
    policy_id: Annotated[UUID | None, Form()] = None,
) -> DocumentUploadOut:
    if rider_header is not None and rider_header != rider_id:
        raise ForbiddenError(
            "Rider header does not match the uploaded rider.",
            code="rider_scope_mismatch",
        )
    # ``rider_name`` is accepted for the documented upload contract; rider
    # records are seeded/onboarded separately and are never silently modified.
    _ = rider_name

    data = await file.read(settings.max_upload_bytes + 1)
    await file.close()
    result = intake.upload(
        session,
        rider_id=rider_id,
        filename=file.filename,
        declared_mime=file.content_type,
        data=data,
        document_name=document_name,
        rider_policy_id=policy_id,
    )
    document = result.document
    response.status_code = 200 if result.duplicate else 202
    return DocumentUploadOut(
        document_id=document.id,
        rider_id=document.rider_id,
        policy_id=document.rider_policy_id,
        status=document.document_status,
        duplicate=result.duplicate,
        uploaded_at=document.uploaded_at,
    )


@router.get(
    "/policies/documents/{document_id}",
    response_model=DocumentStatusOut,
    summary="Get document processing status",
)
def get_policy_document(
    document_id: UUID,
    rider: RiderHeader,
    session: DbSession,
) -> DocumentStatusOut:
    return PolicyQueryService(session).get_document_status(document_id=document_id, rider_id=rider)


@router.post(
    "/policies/documents/{document_id}/retry",
    response_model=DocumentRetryOut,
    status_code=202,
    summary="Re-queue a failed or incomplete document for processing",
)
def retry_policy_document(
    document_id: UUID,
    response: Response,
    rider: RiderHeader,
    session: DbSession,
    intake: Annotated[PolicyIntakeService, Depends(get_intake_service)],
) -> DocumentRetryOut:
    document = intake.retry(session, document_id=document_id, rider_id=rider)
    response.status_code = 200 if document.document_status == "classified" else 202
    return DocumentRetryOut(
        document_id=document.id,
        status=document.document_status,
    )


@router.get(
    "/riders/{rider_id}/policies",
    response_model=PolicyListOut,
    summary="List a rider's policies",
)
def list_rider_policies(
    rider_id: UUID,
    rider: RiderHeader,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PolicyListOut:
    ensure_rider_scope(rider_id, rider)
    return PolicyQueryService(session).list_policies(rider_id=rider_id, limit=limit, offset=offset)


@router.get(
    "/policies/{policy_id}",
    response_model=PolicyDetailOut,
    summary="Get policy summary, nine-category status, and sourced clauses",
)
def get_policy(policy_id: UUID, rider: RiderHeader, session: DbSession) -> PolicyDetailOut:
    return PolicyQueryService(session).get_policy_detail(policy_id=policy_id, rider_id=rider)


def get_behavior_voice_draft_service(
    translator: Annotated[TextTranslationProvider, Depends(get_text_translation_provider)],
    llm_client: Annotated[StructuredLLMClient, Depends(get_local_llm_client)],
) -> BehaviorVoiceDraftService:
    return BehaviorVoiceDraftService(translator=translator, llm_client=llm_client)


@router.post(
    "/riders/{rider_id}/behavior-drafts",
    response_model=BehaviorVoiceDraftOut,
    summary="Extract a reviewable behavior profile draft from a voice transcript",
)
async def create_behavior_voice_draft(
    rider_id: UUID,
    payload: BehaviorVoiceDraftIn,
    rider: RiderHeader,
    service: Annotated[BehaviorVoiceDraftService, Depends(get_behavior_voice_draft_service)],
) -> BehaviorVoiceDraftOut:
    ensure_rider_scope(rider_id, rider)
    return await run_in_threadpool(
        service.create_draft,
        payload.transcript,
        language_code=payload.language_code,
    )


@router.patch(
    "/policies/{policy_id}",
    response_model=PolicyDetailOut,
    summary="Correct policy identity fields (rider-confirmed corrections)",
)
def update_policy(
    policy_id: UUID,
    payload: PolicyUpdateIn,
    rider: RiderHeader,
    session: DbSession,
) -> PolicyDetailOut:
    return PolicyQueryService(session).update_policy_identity(
        policy_id=policy_id, rider_id=rider, payload=payload
    )


@router.put(
    "/riders/{rider_id}/behavior",
    response_model=BehaviorOut,
    summary="Create or replace a rider's behaviour profile",
)
def put_rider_behavior(
    rider_id: UUID,
    payload: BehaviorUpsertIn,
    rider: RiderHeader,
    session: DbSession,
) -> BehaviorOut:
    ensure_rider_scope(rider_id, rider)
    return PolicyQueryService(session).upsert_behavior(rider_id=rider_id, payload=payload)


@router.get(
    "/riders/{rider_id}/behavior",
    response_model=BehaviorOut,
    summary="Get a rider's stored behaviour profile",
)
def get_rider_behavior(rider_id: UUID, rider: RiderHeader, session: DbSession) -> BehaviorOut:
    ensure_rider_scope(rider_id, rider)
    return PolicyQueryService(session).get_behavior(rider_id=rider_id)
