"""FastAPI application factory with injectable providers, storage, and jobs."""

from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from typing import Any, cast

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, sessionmaker

from app import __version__
from app.component1.policies.classification import ClauseClassifier, SummaryGenerator
from app.component1.policies.extraction import (
    DocumentExtractor,
    PdfiumRenderer,
    TesseractOcrEngine,
)
from app.component1.policies.identity import RegexPolicyIdentityExtractor
from app.component1.policies.intake import PROCESS_DOCUMENT_JOB, PolicyIntakeService
from app.component1.policies.processing import PolicyProcessingService
from app.component1.policies.router import router as policies_router
from app.component1.recommendations.router import router as recommendations_router
from app.component2.evidence import EvidenceService
from app.component2.intake import ClaimIntakeService
from app.component2.policy_context import DatabasePolicyContextReader
from app.component2.readiness import (
    PROCESS_CLAIM_ASSESSMENT_JOB,
    ClaimAssessmentProcessor,
    PolicyContextReaderFactory,
)
from app.component2.router import router as claims_router
from app.component2.service import ClaimsService
from app.shared.api.health import router as health_router
from app.shared.core.config import Settings, get_settings
from app.shared.core.errors import register_exception_handlers
from app.shared.core.logging import configure_logging
from app.shared.core.middleware import RequestContextMiddleware
from app.shared.db.session import build_engine, build_session_factory
from app.shared.jobs.base import InlineJobQueue, JobQueue
from app.shared.jobs.queue import SqlJobQueue
from app.shared.jobs.worker import JobWorker
from app.shared.providers.chat_completions import (
    GROQ_BASE_URL,
    OLLAMA_BASE_URL,
    OPENAI_BASE_URL,
    OpenAICompatibleChatProvider,
)
from app.shared.providers.fallback import FallbackStructuredLLMClient
from app.shared.providers.sarvam import SarvamVoiceProvider, VoiceProvider
from app.shared.providers.structured_llm import StructuredLLMClient
from app.shared.storage.base import FileStorage, LocalFileStorage
from app.shared.voice.router import router as voice_router


def _build_llm_client(settings: Settings) -> StructuredLLMClient:
    provider_options = {
        "timeout_seconds": settings.llm_timeout_seconds,
        "max_retries": settings.llm_max_retries,
        "retry_max_delay_seconds": settings.llm_retry_max_delay_seconds,
    }
    return FallbackStructuredLLMClient(
        [
            _build_local_llm_client(settings),
            OpenAICompatibleChatProvider(
                provider="groq",
                base_url=GROQ_BASE_URL,
                model=settings.groq_model,
                api_key=settings.groq_api_key,
                **provider_options,
            ),
            OpenAICompatibleChatProvider(
                provider="openai",
                base_url=OPENAI_BASE_URL,
                model=settings.openai_model,
                api_key=settings.openai_api_key,
                **provider_options,
            ),
        ],
        cloud_fallback_enabled=settings.llm_cloud_fallback_enabled,
    )


def _build_local_llm_client(settings: Settings) -> OpenAICompatibleChatProvider:
    return OpenAICompatibleChatProvider(
        provider="ollama",
        base_url=settings.ollama_base_url or OLLAMA_BASE_URL,
        model=settings.ollama_model,
        api_key=None,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=settings.ollama_max_retries,
        retry_max_delay_seconds=settings.llm_retry_max_delay_seconds,
    )


def create_app(
    settings: Settings | None = None,
    *,
    session_factory: sessionmaker[Session] | None = None,
    storage: FileStorage | None = None,
    extractor: Any | None = None,
    llm_client: StructuredLLMClient | None = None,
    local_llm_client: StructuredLLMClient | None = None,
    voice_provider: VoiceProvider | None = None,
    policy_context_reader_factory: PolicyContextReaderFactory | None = None,
    ocr_engine: Any | None = None,
    identity_extractor: Any | None = None,
    classifier: ClauseClassifier | None = None,
    summary_generator: SummaryGenerator | None = None,
    inline_jobs: bool = False,
    run_worker: bool | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(
        settings.log_level,
        log_file_path=settings.log_file_path,
        max_bytes=settings.log_max_bytes,
        backup_count=settings.log_backup_count,
    )

    owned_engine = None
    if session_factory is None:
        owned_engine = build_engine(settings)
        session_factory = build_session_factory(owned_engine)

    storage_impl: FileStorage = storage or LocalFileStorage(settings.storage_root)
    llm_impl = llm_client or _build_llm_client(settings)
    local_llm_impl = local_llm_client or _build_local_llm_client(settings)
    voice_impl: VoiceProvider = voice_provider or SarvamVoiceProvider(settings)
    extractor_impl = extractor or DocumentExtractor(
        settings,
        ocr=ocr_engine or TesseractOcrEngine(settings),
        renderer=PdfiumRenderer(),
    )
    identity_impl = identity_extractor or RegexPolicyIdentityExtractor()
    classifier_impl = classifier or ClauseClassifier(llm_impl, settings)
    summary_impl = summary_generator or SummaryGenerator(llm_impl, settings)

    claim_assessment_processor = ClaimAssessmentProcessor(
        session_factory=session_factory,
        llm_client=llm_impl,
        settings=settings,
        policy_reader_factory=(policy_context_reader_factory or DatabasePolicyContextReader),
    )
    processing_service = PolicyProcessingService(
        session_factory=session_factory,
        storage=storage_impl,
        extractor=extractor_impl,
        identity_extractor=identity_impl,
        classifier=classifier_impl,
        summary_generator=summary_impl,
        settings=settings,
    )
    handlers = {
        PROCESS_DOCUMENT_JOB: processing_service.job_handler(),
        PROCESS_CLAIM_ASSESSMENT_JOB: claim_assessment_processor.job_handler(),
    }

    queue: JobQueue = cast(
        JobQueue, InlineJobQueue(handlers) if inline_jobs else SqlJobQueue(settings)
    )

    intake_service = PolicyIntakeService(
        settings=settings,
        storage=storage_impl,
        queue=queue,
    )
    claims_service = ClaimsService(
        intake=ClaimIntakeService(
            llm_client=llm_impl,
            voice_provider=voice_impl,
            max_upload_bytes=settings.max_upload_bytes,
            min_voice_confidence=settings.sarvam_min_confidence,
        ),
        evidence=EvidenceService(
            storage=storage_impl,
            max_upload_bytes=settings.max_upload_bytes,
        ),
        assessment=claim_assessment_processor,
        queue=queue,
    )

    worker: JobWorker | None = None
    should_run_worker = (
        settings.jobs_enabled if run_worker is None else run_worker
    ) and isinstance(queue, SqlJobQueue)
    if should_run_worker and isinstance(queue, SqlJobQueue):
        worker = JobWorker(
            queue=queue,
            session_factory=session_factory,
            handlers=handlers,
            settings=settings,
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if worker is not None:
            worker.start()
        try:
            yield
        finally:
            if worker is not None:
                worker.stop()
            if owned_engine is not None:
                owned_engine.dispose()

    fastapi_options: dict[str, Any] = {}
    fastapi_parameters = inspect.signature(FastAPI).parameters
    if "max_body_size" in fastapi_parameters:
        fastapi_options["max_body_size"] = settings.max_upload_bytes + 64 * 1024
    if "form_limits" in fastapi_parameters:
        fastapi_options["form_limits"] = {
            "max_fields": 8,
            "max_files": 1,
            "max_part_size": 16 * 1024,
        }

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "Assura backend prototype. Policy explanations and rankings are AI-assisted "
            "preparation aids, not insurer decisions or guarantees of coverage. Claims "
            "are prepared and logged locally; no insurer submission is performed."
        ),
        lifespan=lifespan,
        **fastapi_options,
    )
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.storage = storage_impl
    app.state.extractor = extractor_impl
    app.state.identity_extractor = identity_impl
    app.state.clause_classifier = classifier_impl
    app.state.summary_generator = summary_impl
    app.state.llm_client = llm_impl
    app.state.local_llm_client = local_llm_impl
    app.state.voice_provider = voice_impl
    app.state.job_queue = queue
    app.state.policy_intake_service = intake_service
    app.state.policy_processing_service = processing_service
    app.state.job_worker = worker
    app.state.claims_service = claims_service
    app.state.claim_assessment_processor = claim_assessment_processor

    app.add_middleware(RequestContextMiddleware)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH"],
            allow_headers=[
                "Content-Type",
                "Idempotency-Key",
                "X-Rider-Id",
                "X-Request-Id",
            ],
        )

    register_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(policies_router, prefix=settings.api_prefix)
    app.include_router(recommendations_router, prefix=settings.api_prefix)
    app.include_router(voice_router, prefix=settings.api_prefix)
    app.include_router(claims_router, prefix=settings.api_prefix)

    return app
