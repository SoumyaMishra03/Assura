"""Document upload/re-queue intake logic for Component 1."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.component1.policies.filetypes import clean_document_name, clean_filename, validate_upload
from app.component1.policies.models import PolicyDocument
from app.component1.policies.repository import PolicyRepository
from app.shared.core.config import Settings
from app.shared.core.errors import ConflictError, StorageError
from app.shared.jobs.base import JobQueue
from app.shared.storage.base import FileStorage

logger = logging.getLogger(__name__)

PROCESS_DOCUMENT_JOB = "process_policy_document"


@dataclass
class UploadResult:
    document: PolicyDocument
    duplicate: bool


class PolicyIntakeService:
    def __init__(
        self,
        *,
        settings: Settings,
        storage: FileStorage,
        queue: JobQueue,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._queue = queue

    def upload(
        self,
        session: Session,
        *,
        rider_id: UUID,
        filename: str | None,
        declared_mime: str | None,
        data: bytes,
        document_name: str | None,
        rider_policy_id: UUID | None = None,
    ) -> UploadResult:
        repo = PolicyRepository(session)
        repo.get_rider_or_404(rider_id)
        if rider_policy_id is not None:
            # Validates ownership and existence (404 for another rider's policy).
            repo.get_policy(rider_policy_id, rider_id)

        validated = validate_upload(
            filename=filename,
            declared_mime=declared_mime,
            data=data,
            max_bytes=self._settings.max_upload_bytes,
        )
        sha256 = hashlib.sha256(data).hexdigest()
        existing = repo.find_document_by_content(rider_id, sha256)
        if existing is not None:
            return UploadResult(document=existing, duplicate=True)

        clean_name = clean_filename(filename)
        document_id = uuid4()
        storage_key = f"policies/{rider_id}/{document_id}.{validated.extension}"
        self._storage.save(storage_key, data)

        document = PolicyDocument(
            id=document_id,
            rider_id=rider_id,
            rider_policy_id=rider_policy_id,
            document_name=clean_document_name(document_name, clean_name),
            original_filename=clean_name,
            detected_format=validated.detected_format,
            mime_type=validated.mime_type,
            storage_key=storage_key,
            document_status="uploaded",
            content_sha256=sha256,
            processing_attempts=0,
        )
        session.add(document)
        try:
            self._queue.enqueue(
                session,
                PROCESS_DOCUMENT_JOB,
                {"document_id": str(document_id)},
            )
            session.commit()
        except IntegrityError:
            session.rollback()
            self._safe_delete(storage_key)
            existing = repo.find_document_by_content(rider_id, sha256)
            if existing is not None:
                return UploadResult(document=existing, duplicate=True)
            raise
        except Exception:
            session.rollback()
            self._safe_delete(storage_key)
            raise

        self._queue.drain()
        session.refresh(document)
        logger.info(
            "policy_document_uploaded",
            extra={"document_id": str(document_id), "document_status": document.document_status},
        )
        return UploadResult(document=document, duplicate=False)

    def retry(self, session: Session, *, document_id: UUID, rider_id: UUID) -> PolicyDocument:
        repo = PolicyRepository(session)
        repo.get_rider_or_404(rider_id)
        document = repo.get_document(document_id, rider_id)
        if document.document_status == "classified":
            raise ConflictError(
                "Document is already classified.",
                code="document_already_classified",
            )
        if document.document_status == "extracting":
            raise ConflictError(
                "Document is currently being processed.",
                code="document_processing",
            )

        document.document_status = "uploaded"
        document.processing_error = None
        document.processing_started_at = None
        document.processing_completed_at = None
        self._queue.enqueue(
            session,
            PROCESS_DOCUMENT_JOB,
            {"document_id": str(document_id)},
        )
        session.commit()
        self._queue.drain()
        session.refresh(document)
        logger.info(
            "policy_document_requeued",
            extra={"document_id": str(document_id)},
        )
        return document

    def _safe_delete(self, storage_key: str) -> None:
        try:
            self._storage.delete(storage_key)
        except StorageError:
            logger.warning("storage_cleanup_failed", extra={"storage_key": storage_key})
