"""Structured incident extraction and persisted text/voice claim intake."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.component2.lifecycle import ensure_claim_editable, record_claim_event, transition_claim
from app.component2.models import Claim
from app.component2.repository import ClaimRepository
from app.component2.schemas import ClaimIntakeIn, ClaimProfile
from app.shared.core.errors import (
    AppError,
    ConflictError,
    FileTooLargeError,
    ProviderMalformedOutputError,
    ValidationAppError,
)
from app.shared.core.time import utcnow
from app.shared.db.models import VoiceSession, VoiceTurn
from app.shared.files import clean_filename
from app.shared.providers.sarvam import VoiceProvider
from app.shared.providers.structured_llm import StructuredLLMClient

logger = logging.getLogger(__name__)

CLAIM_INTAKE_TASK = "claim_intake"


def _request_fingerprint(payload: ClaimIntakeIn) -> str:
    canonical = json.dumps(
        payload.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _audio_request_fingerprint(audio: bytes, language_code: str) -> str:
    digest = hashlib.sha256()
    digest.update(language_code.strip().encode("utf-8"))
    digest.update(b"\0")
    digest.update(audio)
    return digest.hexdigest()


def _normalize_idempotency_key(key: str | None) -> str | None:
    if key is None:
        return None
    normalized = key.strip()
    if not normalized:
        raise ValidationAppError(
            "Idempotency-Key must not be blank.",
            code="invalid_idempotency_key",
        )
    return normalized


@dataclass(frozen=True)
class ClaimIntakeResult:
    claim: Claim
    profile: ClaimProfile
    duplicate: bool


class ClaimIntakeService:
    def __init__(
        self,
        *,
        llm_client: StructuredLLMClient,
        voice_provider: VoiceProvider,
        max_upload_bytes: int,
        min_voice_confidence: float,
    ) -> None:
        self._llm_client = llm_client
        self._voice_provider = voice_provider
        self._max_upload_bytes = max_upload_bytes
        self._min_voice_confidence = min_voice_confidence

    def transcribe_and_intake(
        self,
        session: Session,
        *,
        rider_id: UUID,
        audio: bytes,
        filename: str | None,
        language_code: str,
        idempotency_key: str | None = None,
    ) -> ClaimIntakeResult:
        language_code = language_code.strip()
        if not language_code or any(character.isspace() for character in language_code):
            raise ValidationAppError(
                "Language code must be a non-empty language tag.",
                code="invalid_language_code",
            )
        if not audio:
            raise ValidationAppError("Audio file is empty.", code="empty_file")
        if len(audio) > self._max_upload_bytes:
            raise FileTooLargeError(
                "Audio upload exceeds the configured size limit.",
                details={"max_bytes": self._max_upload_bytes},
            )
        repository = ClaimRepository(session)
        rider = repository.ensure_rider(rider_id)
        if rider.consent_status != "granted":
            raise ConflictError(
                "Rider consent is required before saving claim details.",
                code="rider_consent_required",
            )
        idempotency_key = _normalize_idempotency_key(idempotency_key)
        request_fingerprint = _audio_request_fingerprint(audio, language_code)
        if idempotency_key is not None:
            existing = repository.find_by_idempotency_key(rider_id, idempotency_key)
            if existing is not None:
                if existing.idempotency_fingerprint != request_fingerprint:
                    raise ConflictError(
                        "Idempotency-Key was already used for different claim details.",
                        code="idempotency_key_reused",
                    )
                return ClaimIntakeResult(
                    claim=existing,
                    profile=ClaimProfile.model_validate(existing.structured_profile),
                    duplicate=True,
                )

        try:
            transcript = self._voice_provider.transcribe(
                audio,
                language_code,
                filename=clean_filename(filename),
            )
        except AppError as exc:
            logger.warning(
                "claim_voice_transcription_failed",
                extra={
                    "rider_id": str(rider_id),
                    "error_code": exc.code,
                    "error_type": type(exc).__name__,
                },
            )
            raise
        if (
            not isinstance(transcript.text, str)
            or not isinstance(transcript.language_code, str)
            or len(transcript.text) > 10_000
            or len(transcript.language_code) > 16
            or not transcript.language_code.strip()
            or any(character.isspace() for character in transcript.language_code.strip())
            or (transcript.confidence is not None and not 0 <= transcript.confidence <= 1)
        ):
            raise ProviderMalformedOutputError(
                "Voice provider returned malformed transcription output."
            )
        if transcript.confidence is not None and transcript.confidence < self._min_voice_confidence:
            logger.warning(
                "claim_voice_transcription_rejected",
                extra={
                    "rider_id": str(rider_id),
                    "error_code": "transcription_confidence_too_low",
                    "confidence": transcript.confidence,
                    "threshold": self._min_voice_confidence,
                },
            )
            raise ValidationAppError(
                "Speech transcription confidence is too low; please retry or use text intake.",
                code="transcription_confidence_too_low",
            )
        if not transcript.text.strip():
            raise ValidationAppError(
                "Speech transcription did not contain usable text.",
                code="empty_transcription",
            )
        result = self.intake(
            session,
            rider_id=rider_id,
            payload=ClaimIntakeIn(
                description=transcript.text,
                source_channel="voice",
                language_code=transcript.language_code,
            ),
            idempotency_key=idempotency_key,
            request_fingerprint=request_fingerprint,
        )
        logger.info(
            "claim_voice_transcribed",
            extra={
                "claim_id": str(result.claim.id),
                "rider_id": str(result.claim.rider_id),
                "language_code": transcript.language_code,
                "provider": transcript.provider,
                "duplicate": result.duplicate,
            },
        )
        return result

    def intake(
        self,
        session: Session,
        *,
        rider_id: UUID,
        payload: ClaimIntakeIn,
        idempotency_key: str | None = None,
        request_fingerprint: str | None = None,
    ) -> ClaimIntakeResult:
        repository = ClaimRepository(session)
        rider = repository.ensure_rider(rider_id)
        if rider.consent_status != "granted":
            raise ConflictError(
                "Rider consent is required before saving claim details.",
                code="rider_consent_required",
            )

        idempotency_key = _normalize_idempotency_key(idempotency_key)
        request_fingerprint = request_fingerprint or _request_fingerprint(payload)
        if idempotency_key is not None:
            existing = repository.find_by_idempotency_key(rider_id, idempotency_key)
            if existing is not None:
                if existing.idempotency_fingerprint != request_fingerprint:
                    raise ConflictError(
                        "Idempotency-Key was already used for different claim details.",
                        code="idempotency_key_reused",
                    )
                return ClaimIntakeResult(
                    claim=existing,
                    profile=ClaimProfile.model_validate(existing.structured_profile),
                    duplicate=True,
                )

        try:
            profile = self._extract_profile(payload)
        except AppError as exc:
            logger.warning(
                "claim_intake_extraction_failed",
                extra={
                    "rider_id": str(rider_id),
                    "error_code": exc.code,
                    "error_type": type(exc).__name__,
                },
            )
            raise
        session_id = uuid4() if payload.source_channel in {"voice", "mixed"} else None
        if session_id is not None:
            session.add(
                VoiceSession(
                    id=session_id,
                    rider_id=rider_id,
                    purpose="claim_intake",
                    language_code=payload.language_code,
                    provider="sarvam",
                    started_at=utcnow(),
                )
            )
            session.flush()

        claim = Claim(
            id=uuid4(),
            rider_id=rider_id,
            voice_session_id=session_id,
            incident_type=profile.incident_type,
            status="draft",
            source_channel=payload.source_channel,
            rider_description=payload.description,
            incident_summary=profile.incident_summary,
            incident_at=profile.incident_at,
            incident_location=profile.incident_location,
            latitude=profile.latitude,
            longitude=profile.longitude,
            estimated_income_loss_inr=profile.estimated_income_loss_inr,
            structured_profile=profile.model_dump(mode="json"),
            reported_at=utcnow(),
            updated_at=utcnow(),
            idempotency_key=idempotency_key,
            idempotency_fingerprint=(request_fingerprint if idempotency_key is not None else None),
        )
        session.add(claim)
        session.flush()

        if session_id is not None:
            session.add(
                VoiceTurn(
                    id=uuid4(),
                    voice_session_id=session_id,
                    turn_number=1,
                    speaker="rider",
                    transcript=payload.description,
                    stt_provider="sarvam",
                )
            )
            assistant_text = (
                "I recorded the incident details. Please answer the follow-up questions."
                if profile.follow_up_questions
                else "I recorded the incident details for your review."
            )
            session.add(
                VoiceTurn(
                    id=uuid4(),
                    voice_session_id=session_id,
                    turn_number=2,
                    speaker="assistant",
                    transcript=assistant_text,
                    tts_provider="sarvam",
                )
            )

        transition_claim(
            claim,
            "intake",
            repository=repository,
            actor_type="assistant",
            event_type="claim_intake_created",
            details={
                "source_channel": payload.source_channel,
                "has_follow_up_questions": bool(profile.follow_up_questions),
            },
        )
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            if idempotency_key is not None:
                existing = repository.find_by_idempotency_key(rider_id, idempotency_key)
                if existing is not None and existing.idempotency_fingerprint == request_fingerprint:
                    return ClaimIntakeResult(
                        claim=existing,
                        profile=ClaimProfile.model_validate(existing.structured_profile),
                        duplicate=True,
                    )
            raise

        session.refresh(claim)
        logger.info(
            "claim_intake_persisted",
            extra={
                "claim_id": str(claim.id),
                "rider_id": str(claim.rider_id),
                "source_channel": claim.source_channel,
                "has_follow_up_questions": bool(profile.follow_up_questions),
            },
        )
        return ClaimIntakeResult(claim=claim, profile=profile, duplicate=False)

    def update(
        self,
        session: Session,
        *,
        claim: Claim,
        updated_fields: dict,
    ) -> ClaimProfile:
        ensure_claim_editable(claim)
        profile_data = dict(claim.structured_profile or {})
        voice_session = (
            session.get(VoiceSession, claim.voice_session_id)
            if claim.voice_session_id is not None
            else None
        )
        try:
            extracted = self._extract_profile(
                ClaimIntakeIn(
                    description=claim.rider_description,
                    source_channel=claim.source_channel,
                    language_code=voice_session.language_code if voice_session else "en-IN",
                ),
                previous_profile=profile_data,
                corrections=updated_fields,
            )
        except AppError as exc:
            logger.warning(
                "claim_correction_extraction_failed",
                extra={
                    "claim_id": str(claim.id),
                    "rider_id": str(claim.rider_id),
                    "error_code": exc.code,
                    "error_type": type(exc).__name__,
                },
            )
            raise
        profile_data.update(extracted.model_dump(mode="json", exclude_unset=True))
        profile_data.update(updated_fields)
        profile = ClaimProfile.model_validate(profile_data)

        repository = ClaimRepository(session)
        old_status = claim.status
        claim.incident_type = profile.incident_type
        claim.incident_summary = profile.incident_summary
        claim.incident_at = profile.incident_at
        claim.incident_location = profile.incident_location
        claim.latitude = profile.latitude
        claim.longitude = profile.longitude
        claim.estimated_income_loss_inr = profile.estimated_income_loss_inr
        claim.structured_profile = profile.model_dump(mode="json")

        if claim.status in {"evidence_needed", "ready_for_review"}:
            transition_claim(
                claim,
                "intake",
                repository=repository,
                actor_type="rider",
                event_type="claim_details_corrected",
                details={"fields": sorted(updated_fields)},
            )
        else:
            record_claim_event(
                claim,
                repository=repository,
                event_type="claim_details_corrected",
                actor_type="rider",
                details={"fields": sorted(updated_fields), "previous_status": old_status},
            )
        claim.current_assessment_job_id = None
        session.commit()
        session.refresh(claim)
        logger.info(
            "claim_details_corrected",
            extra={
                "claim_id": str(claim.id),
                "rider_id": str(claim.rider_id),
                "fields": sorted(updated_fields),
            },
        )
        return profile

    def _extract_profile(
        self,
        payload: ClaimIntakeIn,
        *,
        previous_profile: dict | None = None,
        corrections: dict | None = None,
    ) -> ClaimProfile:
        result = self._llm_client.generate_structured(
            CLAIM_INTAKE_TASK,
            (
                "Extract only facts explicitly stated in the rider's incident description. "
                "Never invent a date, location, amount, policy term, injury, or evidence. "
                "Use null for unknown scalar facts and list unknown decision-relevant facts "
                "in missing_details with concise follow_up_questions. This is claim "
                "preparation, not an insurer decision."
            ),
            {
                "description": payload.description,
                "language_code": payload.language_code,
                "previous_profile": previous_profile,
                "rider_corrections": corrections,
                "supported_incident_types": [
                    "accident",
                    "hospitalization",
                    "bandh",
                    "severe_weather",
                    "breakdown",
                    "other",
                ],
            },
            ClaimProfile,
        )
        logger.info(
            "claim_intake_extraction_completed",
            extra={"provider": result.provider, "model": result.model},
        )
        return result.value
