"""Shared FastAPI dependencies (database session, rider scope header)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.shared.core.config import Settings
from app.shared.core.errors import BadRequestError, ForbiddenError, ValidationAppError
from app.shared.providers.sarvam_translation import SarvamTextTranslationProvider
from app.shared.providers.structured_llm import StructuredLLMClient
from app.shared.providers.translation import TextTranslationProvider


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_local_llm_client(request: Request) -> StructuredLLMClient:
    return request.app.state.local_llm_client


def get_text_translation_provider(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> TextTranslationProvider:
    return SarvamTextTranslationProvider(settings)


def get_db(request: Request) -> Iterator[Session]:
    session_factory = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def _parse_rider_uuid(raw: str) -> UUID:
    try:
        return UUID(raw.strip())
    except (ValueError, AttributeError) as exc:
        raise ValidationAppError(
            "X-Rider-Id must be a valid UUID.", code="invalid_rider_id"
        ) from exc


def get_rider_header(
    x_rider_id: Annotated[str | None, Header(alias="X-Rider-Id")] = None,
) -> UUID:
    """Prototype rider identity: the ``X-Rider-Id`` header must be a UUID."""

    if not x_rider_id:
        raise BadRequestError("X-Rider-Id header is required.", code="rider_id_required")
    return _parse_rider_uuid(x_rider_id)


def get_optional_rider_header(
    x_rider_id: Annotated[str | None, Header(alias="X-Rider-Id")] = None,
) -> UUID | None:
    if x_rider_id is None:
        return None
    return _parse_rider_uuid(x_rider_id)


def ensure_rider_scope(path_rider_id: UUID, header_rider_id: UUID) -> None:
    if path_rider_id != header_rider_id:
        raise ForbiddenError(
            "Rider header does not match the requested rider.",
            code="rider_scope_mismatch",
        )


RiderHeader = Annotated[UUID, Depends(get_rider_header)]
DbSession = Annotated[Session, Depends(get_db)]
