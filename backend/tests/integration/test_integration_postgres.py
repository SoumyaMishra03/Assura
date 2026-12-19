"""PostgreSQL integration test (skipped unless a disposable DB URL is set).

Run with a disposable database only, for example::

    ASSURA_TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/assura_test \\
        python -m pytest -m integration

The test resets the ``public`` schema of the database named in
``ASSURA_TEST_DATABASE_URL`` and applies the Alembic migrations from scratch.
Never point it at a database containing data you care about.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from app.component1.policies.intake import PROCESS_DOCUMENT_JOB
from app.shared.core.config import Settings
from app.shared.factory import create_app
from app.shared.jobs.worker import JobWorker
from app.shared.providers.fakes import FakeOpenRouterClient, FakeVoiceProvider
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import (
    PDF_BYTES,
    RIDER_1,
    StubExtractor,
    classification_for_pages,
    default_summary_response,
    seed_products,
    seed_rider,
)

pytestmark = pytest.mark.integration

DATABASE_URL = os.environ.get("ASSURA_TEST_DATABASE_URL")
backend_root = Path(__file__).resolve().parents[2]


def _require_url() -> str:
    if not DATABASE_URL:
        pytest.skip("ASSURA_TEST_DATABASE_URL is not set")
    if "sqlite" in DATABASE_URL:
        pytest.skip("PostgreSQL integration test requires a PostgreSQL URL")
    return DATABASE_URL


def test_migrations_durable_job_processing_and_constraints(
    tmp_path,
) -> None:
    url = _require_url()
    engine = create_engine(url, future=True, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    engine.dispose()

    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    # env.py reads ASSURA_DATABASE_URL; point it at the disposable test DB.
    os.environ["ASSURA_DATABASE_URL"] = url
    from app.shared.core.config import get_settings

    get_settings.cache_clear()
    command.upgrade(config, "head")

    engine = create_engine(url, future=True)
    session_factory = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False, future=True
    )
    with session_factory() as session:
        seed_rider(session)
        seed_products(session)

    settings = Settings(
        environment="test",
        database_url=url,
        storage_root=tmp_path / "storage",
        openrouter_api_key=None,
        sarvam_api_key=None,
        jobs_enabled=False,
        min_native_text_chars=10,
    )
    fake = FakeOpenRouterClient(
        responses={
            "policy_page_classification": classification_for_pages(),
            "policy_summary": default_summary_response(),
        }
    )
    from tests.conftest import MemoryStorage

    app = create_app(
        settings,
        session_factory=session_factory,
        storage=MemoryStorage(),
        extractor=StubExtractor(),
        openrouter=fake,
        voice_provider=FakeVoiceProvider(),
        inline_jobs=False,
        run_worker=False,
    )
    from fastapi.testclient import TestClient

    headers = {"X-Rider-Id": str(RIDER_1)}
    with TestClient(app) as client:
        uploaded = client.post(
            "/api/v1/policies/documents",
            headers=headers,
            data={"rider_id": str(RIDER_1)},
            files={"file": ("policy.pdf", PDF_BYTES, "application/pdf")},
        )
        assert uploaded.status_code == 202
        body = uploaded.json()
        assert body["status"] == "uploaded"

        worker = JobWorker(
            queue=app.state.job_queue,
            session_factory=session_factory,
            handlers={PROCESS_DOCUMENT_JOB: app.state.policy_processing_service.job_handler()},
            settings=settings,
        )
        assert worker.run_once() is True

        status = client.get(
            f"/api/v1/policies/documents/{body['document_id']}", headers=headers
        ).json()
        assert status["status"] == "classified"
        assert status["page_count"] == 2
        assert status["policy_id"] is not None

        detail_response = client.get(f"/api/v1/policies/{status['policy_id']}", headers=headers)
        assert detail_response.status_code == 200, detail_response.text
        detail = detail_response.json()
        assert len(detail["category_status"]) == 9
        assert len(detail["clauses"]) == 3

    # PostgreSQL-only check constraint: storage_key must not be a Drive path.
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO policy_documents "
                "(id, rider_id, document_name, original_filename, detected_format, "
                "mime_type, storage_key, document_status, processing_attempts) "
                "VALUES (gen_random_uuid(), :rider_id, 'x', 'x.pdf', 'pdf', "
                "'application/pdf', 'C:/Users/evil/x.pdf', 'uploaded', 0)"
            ),
            {"rider_id": RIDER_1},
        )

    with Session(engine) as session:
        count = session.execute(
            text("SELECT count(*) FROM background_jobs WHERE status = 'succeeded'")
        ).scalar_one()
        assert count == 1
    engine.dispose()
