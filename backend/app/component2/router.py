"""HTTP routes for rider-scoped claim preparation and local logging."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    Path,
    Request,
    Response,
    UploadFile,
)

from app.component2.schemas import (
    ClaimAssessmentStatusOut,
    ClaimCorrectionIn,
    ClaimCorrectionOut,
    ClaimDetailOut,
    ClaimIntakeIn,
    ClaimIntakeOut,
    ClaimLogOut,
    EvidenceType,
    EvidenceUploadOut,
)
from app.component2.service import ClaimsService
from app.shared.core.config import Settings
from app.shared.deps import DbSession, RiderHeader, get_settings_dep

router = APIRouter(prefix="/claims", tags=["claims"])


def get_claims_service(request: Request) -> ClaimsService:
    return request.app.state.claims_service


ClaimsServiceDep = Annotated[ClaimsService, Depends(get_claims_service)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


@router.post("/intake", response_model=ClaimIntakeOut, status_code=201)
def create_claim_intake(
    payload: ClaimIntakeIn,
    response: Response,
    session: DbSession,
    rider_id: RiderHeader,
    service: ClaimsServiceDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)],
) -> ClaimIntakeOut:
    result = service.create_intake(
        session,
        rider_id=rider_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    response.status_code = 200 if result.duplicate else 201
    response.headers["Location"] = f"{settings.api_prefix}/claims/{result.claim_id}"
    return result


@router.post("/intake/voice", response_model=ClaimIntakeOut, status_code=201)
def create_voice_claim_intake(
    response: Response,
    session: DbSession,
    rider_id: RiderHeader,
    service: ClaimsServiceDep,
    settings: SettingsDep,
    file: Annotated[UploadFile, File()],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)],
    language_code: Annotated[str, Form(min_length=2, max_length=16)] = "en-IN",
) -> ClaimIntakeOut:
    data = file.file.read(settings.max_upload_bytes + 1)
    result = service.create_voice_intake(
        session,
        rider_id=rider_id,
        audio=data,
        filename=file.filename,
        language_code=language_code,
        idempotency_key=idempotency_key,
    )
    response.status_code = 200 if result.duplicate else 201
    response.headers["Location"] = f"{settings.api_prefix}/claims/{result.claim_id}"
    return result


@router.get("/{claim_id}", response_model=ClaimDetailOut)
def get_claim(
    claim_id: Annotated[UUID, Path()],
    session: DbSession,
    rider_id: RiderHeader,
    service: ClaimsServiceDep,
) -> ClaimDetailOut:
    return service.get_claim(session, claim_id=claim_id, rider_id=rider_id)


@router.patch("/{claim_id}", response_model=ClaimCorrectionOut)
def correct_claim(
    claim_id: Annotated[UUID, Path()],
    correction: ClaimCorrectionIn,
    session: DbSession,
    rider_id: RiderHeader,
    service: ClaimsServiceDep,
) -> ClaimCorrectionOut:
    return service.correct_claim(
        session,
        claim_id=claim_id,
        rider_id=rider_id,
        correction=correction,
    )


@router.post(
    "/{claim_id}/evidence",
    response_model=EvidenceUploadOut,
    status_code=201,
)
def upload_claim_evidence(
    claim_id: Annotated[UUID, Path()],
    session: DbSession,
    rider_id: RiderHeader,
    service: ClaimsServiceDep,
    settings: SettingsDep,
    evidence_type: Annotated[EvidenceType, Form()],
    file: Annotated[UploadFile, File()],
    response: Response,
    description: Annotated[str | None, Form(max_length=1000)] = None,
) -> EvidenceUploadOut:
    data = file.file.read(settings.max_upload_bytes + 1)
    result = service.upload_evidence(
        session,
        rider_id=rider_id,
        claim_id=claim_id,
        evidence_type=evidence_type,
        filename=file.filename,
        declared_mime=file.content_type,
        description=description,
        data=data,
    )
    response.status_code = 200 if result.duplicate else 201
    return EvidenceUploadOut(
        evidence={
            "evidence_id": result.evidence.id,
            "evidence_type": result.evidence.evidence_type,
            "original_filename": result.evidence.original_filename,
            "description": result.evidence.description,
            "verification_status": result.evidence.verification_status,
            "uploaded_at": result.evidence.uploaded_at,
        },
        duplicate=result.duplicate,
        checklist=result.checklist,
    )


@router.post("/{claim_id}/assess", response_model=ClaimAssessmentStatusOut)
def assess_claim(
    claim_id: Annotated[UUID, Path()],
    response: Response,
    session: DbSession,
    rider_id: RiderHeader,
    service: ClaimsServiceDep,
    settings: SettingsDep,
) -> ClaimAssessmentStatusOut:
    result = service.assess(session, claim_id=claim_id, rider_id=rider_id)
    response.status_code = 202 if result.status in {"pending", "running"} else 200
    if result.job_id is not None:
        response.headers["Location"] = f"{settings.api_prefix}/claims/{claim_id}/readiness"
    return ClaimAssessmentStatusOut(
        claim_id=claim_id,
        assessment_status=result.status,
        job_id=result.job_id,
        report=result.report,
    )


@router.get("/{claim_id}/readiness", response_model=ClaimAssessmentStatusOut)
def get_claim_readiness(
    claim_id: Annotated[UUID, Path()],
    session: DbSession,
    rider_id: RiderHeader,
    service: ClaimsServiceDep,
) -> ClaimAssessmentStatusOut:
    return service.get_readiness(session, claim_id=claim_id, rider_id=rider_id)


@router.post("/{claim_id}/log", response_model=ClaimLogOut)
def log_claim_locally(
    claim_id: Annotated[UUID, Path()],
    session: DbSession,
    rider_id: RiderHeader,
    service: ClaimsServiceDep,
) -> ClaimLogOut:
    return service.log_claim(session, claim_id=claim_id, rider_id=rider_id)
