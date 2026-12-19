"""Evidence validation, private storage, and incident-driven checklists."""

from __future__ import annotations

import hashlib
import json
import logging
import zipfile
from dataclasses import dataclass
from io import BytesIO
from typing import get_args
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.component2.lifecycle import ensure_claim_editable, record_claim_event, transition_claim
from app.component2.models import Claim, ClaimEvidence, ClaimPolicyAssessment
from app.component2.repository import ClaimRepository
from app.component2.schemas import EvidenceChecklistItem, EvidenceType
from app.shared.core.errors import (
    AppError,
    FileTooLargeError,
    StorageError,
    UnsupportedFileTypeError,
)
from app.shared.core.time import utcnow
from app.shared.files import clean_filename
from app.shared.storage.base import FileStorage

logger = logging.getLogger(__name__)

_MIME_BY_FORMAT: dict[str, tuple[str, set[str]]] = {
    "pdf": ("application/pdf", {"pdf"}),
    "png": ("image/png", {"png"}),
    "jpg": ("image/jpeg", {"jpg", "jpeg"}),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        {"docx"},
    ),
    "json": ("application/json", {"json"}),
    "txt": ("text/plain", {"txt"}),
}

_INCIDENT_SUGGESTIONS: dict[str, tuple[tuple[EvidenceType, str], ...]] = {
    "accident": (
        ("photo", "A scene or damage photo may help describe the incident."),
        ("medical_bill", "Medical documentation may help explain reported treatment."),
        ("platform_shift_log", "A shift record may help confirm work context."),
    ),
    "hospitalization": (
        ("medical_bill", "Medical bills or care records may help describe treatment."),
        ("photo", "A relevant photo may help document the reported event."),
    ),
    "bandh": (
        ("platform_shift_log", "A shift record may help document work disruption."),
        ("weather_record", "A local event record may help describe the disruption."),
    ),
    "severe_weather": (
        ("weather_record", "A weather source may help describe local conditions."),
        ("platform_shift_log", "A shift record may help document work disruption."),
    ),
    "breakdown": (
        ("repair_receipt", "A repair receipt may help describe vehicle expenses."),
        ("photo", "A damage photo may help describe the reported breakdown."),
    ),
    "other": (("other", "Any relevant record may help describe the incident."),),
}


@dataclass(frozen=True)
class ValidatedEvidenceFile:
    filename: str
    extension: str
    mime_type: str
    content_sha256: str


@dataclass(frozen=True)
class EvidenceRequirement:
    evidence_type: EvidenceType
    rationale: str
    source_clause_id: UUID | None = None
    required: bool = True


@dataclass(frozen=True)
class EvidenceUploadResult:
    evidence: ClaimEvidence
    duplicate: bool
    checklist: list[EvidenceChecklistItem]


def validate_evidence_file(
    *,
    filename: str | None,
    declared_mime: str | None,
    data: bytes,
    max_bytes: int,
) -> ValidatedEvidenceFile:
    if not data:
        raise UnsupportedFileTypeError("Uploaded evidence is empty.", code="empty_file")
    if len(data) > max_bytes:
        raise FileTooLargeError(
            "Evidence upload exceeds the configured size limit.",
            details={"max_bytes": max_bytes},
        )

    clean_name = clean_filename(filename)
    extension = clean_name.rsplit(".", 1)[1].lower() if "." in clean_name else ""
    detected_format = _detect_format(data, extension)
    if detected_format is None:
        raise UnsupportedFileTypeError(
            "Evidence content does not match a supported file type.",
            code="file_signature_mismatch",
        )

    canonical_mime, extensions = _MIME_BY_FORMAT[detected_format]
    if extension not in extensions:
        raise UnsupportedFileTypeError(
            "Evidence filename does not match its content.",
            code="extension_signature_mismatch",
        )
    declared = (declared_mime or "").split(";", 1)[0].strip().lower()
    accepted_mimes = {canonical_mime}
    if detected_format == "jpg":
        accepted_mimes.add("image/jpg")
    if declared not in accepted_mimes:
        raise UnsupportedFileTypeError(
            "Evidence MIME type does not match its content.",
            code="mime_signature_mismatch",
        )

    return ValidatedEvidenceFile(
        filename=clean_name,
        extension=extension,
        mime_type=canonical_mime,
        content_sha256=hashlib.sha256(data).hexdigest(),
    )


def _detect_format(data: bytes, extension: str) -> str | None:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(BytesIO(data)) as archive:
                names = set(archive.namelist())
        except (OSError, zipfile.BadZipFile):
            return None
        if "[Content_Types].xml" in names and any(name.startswith("word/") for name in names):
            return "docx"
        return None
    if extension == "json":
        try:
            json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return "json"
    if extension == "txt":
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return None
        return "txt"
    return None


def build_evidence_checklist(
    *,
    incident_type: str,
    evidence_types: set[str],
    requirements: list[EvidenceRequirement] | None = None,
    policy_terms_unknown: bool = False,
) -> list[EvidenceChecklistItem]:
    combined: dict[EvidenceType, EvidenceRequirement] = {
        evidence_type: EvidenceRequirement(
            evidence_type=evidence_type,
            rationale=rationale,
            required=False,
        )
        for evidence_type, rationale in _INCIDENT_SUGGESTIONS.get(
            incident_type, _INCIDENT_SUGGESTIONS["other"]
        )
    }
    for requirement in requirements or []:
        current = combined.get(requirement.evidence_type)
        if current is not None and not requirement.required:
            continue
        combined[requirement.evidence_type] = requirement

    checklist = [
        EvidenceChecklistItem(
            evidence_type=evidence_type,
            status=(
                "provided"
                if evidence_type in evidence_types
                else "missing"
                if requirement.required
                else "not_provided"
            ),
            required=requirement.required,
            rationale=requirement.rationale,
            source_clause_id=requirement.source_clause_id,
        )
        for evidence_type, requirement in combined.items()
    ]
    if policy_terms_unknown:
        checklist.append(
            EvidenceChecklistItem(
                evidence_type="other",
                status="unknown",
                required=False,
                rationale=(
                    "Required-document terms were not available in the provided policy "
                    "documents; verify against the complete policy."
                ),
            )
        )
    return checklist


class EvidenceService:
    def __init__(self, *, storage: FileStorage, max_upload_bytes: int) -> None:
        self._storage = storage
        self._max_upload_bytes = max_upload_bytes

    def upload(
        self,
        session: Session,
        *,
        rider_id: UUID,
        claim_id: UUID,
        evidence_type: EvidenceType,
        filename: str | None,
        declared_mime: str | None,
        description: str | None,
        data: bytes,
    ) -> EvidenceUploadResult:
        repository = ClaimRepository(session)
        claim = repository.get_claim_for_update(claim_id, rider_id)
        ensure_claim_editable(claim)
        try:
            validated = validate_evidence_file(
                filename=filename,
                declared_mime=declared_mime,
                data=data,
                max_bytes=self._max_upload_bytes,
            )
        except AppError as exc:
            logger.warning(
                "claim_evidence_rejected",
                extra={
                    "claim_id": str(claim.id),
                    "rider_id": str(claim.rider_id),
                    "error_code": exc.code,
                },
            )
            raise
        existing = repository.find_evidence_by_hash(claim_id, validated.content_sha256)
        if existing is not None:
            return EvidenceUploadResult(
                evidence=existing,
                duplicate=True,
                checklist=self.checklist(claim, repository),
            )

        evidence_id = uuid4()
        storage_key = f"claims/{claim.id}/{evidence_id}.{validated.extension}"
        try:
            self._storage.save(storage_key, data)
        except StorageError as exc:
            logger.error(
                "claim_evidence_storage_failed",
                extra={
                    "claim_id": str(claim.id),
                    "rider_id": str(claim.rider_id),
                    "error_code": exc.code,
                },
            )
            raise
        evidence = ClaimEvidence(
            id=evidence_id,
            claim_id=claim.id,
            evidence_type=evidence_type,
            original_filename=validated.filename,
            storage_key=storage_key,
            description=" ".join(description.split())[:1000] if description else None,
            verification_status="pending",
            uploaded_at=utcnow(),
            content_sha256=validated.content_sha256,
        )
        claim.evidence.append(evidence)
        try:
            if claim.status in {"intake", "ready_for_review"}:
                transition_claim(
                    claim,
                    "evidence_needed",
                    repository=repository,
                    actor_type="rider",
                    event_type="evidence_uploaded",
                    details={"evidence_id": str(evidence_id), "evidence_type": evidence_type},
                )
            else:
                record_claim_event(
                    claim,
                    repository=repository,
                    event_type="evidence_uploaded",
                    actor_type="rider",
                    details={"evidence_id": str(evidence_id), "evidence_type": evidence_type},
                )
            claim.current_assessment_job_id = None
            session.commit()
        except IntegrityError:
            session.rollback()
            self._safe_delete(storage_key)
            existing = repository.find_evidence_by_hash(claim_id, validated.content_sha256)
            if existing is not None:
                return EvidenceUploadResult(
                    evidence=existing,
                    duplicate=True,
                    checklist=self.checklist(claim, repository),
                )
            raise
        except Exception:
            session.rollback()
            self._safe_delete(storage_key)
            raise

        session.refresh(evidence)
        logger.info(
            "claim_evidence_uploaded",
            extra={
                "claim_id": str(claim.id),
                "rider_id": str(claim.rider_id),
                "evidence_id": str(evidence.id),
                "evidence_type": evidence.evidence_type,
                "duplicate": False,
            },
        )
        return EvidenceUploadResult(
            evidence=evidence,
            duplicate=False,
            checklist=self.checklist(claim, repository),
        )

    def checklist(
        self,
        claim: Claim,
        repository: ClaimRepository,
    ) -> list[EvidenceChecklistItem]:
        evidence_types = {evidence.evidence_type for evidence in claim.evidence}
        report = repository.latest_report(claim.id)
        requirements: list[EvidenceRequirement] = []
        policy_terms_unknown = report is None
        if report is not None:
            assessments = repository.assessments_for_version(claim.id, report.version)
            requirements = _requirements_from_assessments(assessments)
            policy_terms_unknown = any(
                item.get("status") == "unknown" for item in report.missing_evidence
            )
        return build_evidence_checklist(
            incident_type=claim.incident_type,
            evidence_types=evidence_types,
            requirements=requirements,
            policy_terms_unknown=policy_terms_unknown,
        )

    def _safe_delete(self, storage_key: str) -> None:
        try:
            self._storage.delete(storage_key)
        except Exception as exc:
            logger.warning(
                "claim_evidence_storage_cleanup_failed",
                extra={"error_type": type(exc).__name__},
            )


def _requirements_from_assessments(
    assessments: list[ClaimPolicyAssessment],
) -> list[EvidenceRequirement]:
    requirements: dict[EvidenceType, EvidenceRequirement] = {}
    for assessment in assessments:
        for item in assessment.assessment.get("required_evidence", []):
            evidence_type = item.get("evidence_type")
            clause_id = item.get("clause_id")
            rationale = item.get("rationale")
            if (
                evidence_type not in get_args(EvidenceType)
                or not isinstance(clause_id, str)
                or not isinstance(rationale, str)
            ):
                continue
            try:
                source_clause_id = UUID(clause_id)
            except ValueError:
                continue
            requirements.setdefault(
                evidence_type,
                EvidenceRequirement(
                    evidence_type=evidence_type,
                    rationale=rationale,
                    required=True,
                    source_clause_id=source_clause_id,
                ),
            )
    return list(requirements.values())
