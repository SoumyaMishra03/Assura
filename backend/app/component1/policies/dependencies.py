"""Component 1 dependency providers backed by application state."""

from __future__ import annotations

from fastapi import Request

from app.component1.policies.extraction import DocumentExtractor
from app.component1.policies.identity import PolicyIdentityExtractor
from app.component1.policies.intake import PolicyIntakeService
from app.shared.jobs.base import JobQueue
from app.shared.storage.base import FileStorage


def get_intake_service(request: Request) -> PolicyIntakeService:
    return request.app.state.policy_intake_service


def get_storage(request: Request) -> FileStorage:
    return request.app.state.storage


def get_extractor(request: Request) -> DocumentExtractor:
    return request.app.state.extractor


def get_identity_extractor(request: Request) -> PolicyIdentityExtractor:
    return request.app.state.identity_extractor


def get_job_queue(request: Request) -> JobQueue:
    return request.app.state.job_queue
