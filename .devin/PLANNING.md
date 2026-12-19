# Assura Backend Plan

## 1. Agreed requirements and scope

### Functional requirements

1. Riders can upload PDF, DOCX, JPG/JPEG, and PNG policy documents.
2. The backend detects and validates file type, extracts text page-by-page (native extraction first, OCR for images/scanned pages), and retains source metadata.
3. OpenRouter classifies only clauses actually present into coverage, exclusions, coverage limits, sub-limits, eligibility, waiting periods, claim conditions, required documents, and definitions. Each clause retains original text, simplified explanation, document, and page references.
4. Riders can retrieve a plain-language policy summary and their clause-level policy details.
5. Recommendations use the rider's stated/consented behaviour profile and a prototype policy catalogue. Each recommendation includes fit rationale and known limits; any unverified or synthetic claim-rate data must be labelled as such.
6. Riders can report an accident, hospitalization, bandh, severe weather disruption, breakdown, or other incident by text or voice. Sarvam handles STT/TTS; OpenRouter can turn the transcript into a structured claim profile and follow-up questions.
7. The claims flow collects evidence, matches the claim to that rider's available policies, identifies supporting/weakening factors, missing evidence, and next actions, and stores versioned readiness reports.
8. The rider can log a claim package in Assura. No insurer submission, claim approval, or insurer investigation is performed by this prototype.

### Non-functional requirements and guardrails

- Backend-only in this phase; no React pages, UI styling, or browser integration tasks.
- Keep policy and claim data isolated by rider ID; validate ownership on every lookup and mutation.
- Use typed request/response models, bounded uploads, timeouts for external calls, structured logs without sensitive payloads, and deterministic error responses.
- Preserve provenance for AI-generated policy/claim findings. Fail safely on incomplete documents, low OCR quality, provider errors, and malformed model output.
- Use a modular monolith to keep the prototype understandable and simple to deploy.
- Prototype target from the pitch: approximately 2,000–3,000 riders over a 30–60 day Bengaluru pilot. For a rough upper planning point, assume 2,500 riders × 5 backend actions/day ÷ 86,400 ≈ 0.15 average requests/sec; at 3× peak, approximately 0.45 requests/sec. This is an estimate, not measured traffic.
- Rough 60-day storage estimate: assume one 5 MB policy upload per rider (2,500 × 5 MB = 12.5 GB) plus one claim for 10% of riders with three 2 MB evidence files each (250 × 3 × 2 MB = 1.5 GB). Add about 1 GB for extracted text/metadata and round up to a 20 GB pilot storage budget including operational headroom. Raw files belong in private object storage; PostgreSQL holds metadata and extracted text. Validate these assumptions with pilot upload limits and retention policy.
- Store uploads outside the database behind private storage keys. PostgreSQL stores metadata, extracted text, clauses, assessments, and references.

## 2. High-level backend design

```text
Later React client
    |
    | HTTPS / JSON + multipart uploads
    v
FastAPI application (modular monolith)
    |-- /api/v1/policies/*       Component 1 (Sanket)
    |-- /api/v1/recommendations Component 1 (Sanket)
    |-- /api/v1/claims/*         Component 2 (you)
    |-- /api/v1/voice/*          shared Sarvam adapter; policy and claim use cases
    |-- /health/live, /health/ready
    |
    |-- policy module ---------- PostgreSQL: policy/document/product tables
    |-- claims module ---------- PostgreSQL: claims/evidence/assessment tables
    |-- providers -------------- OpenRouter and Sarvam adapters
    |-- private file storage --- uploaded policy and claim evidence objects
```

PostgreSQL is the system of record. Start with one modest instance and vertical scaling; add replicas/sharding only when measured growth requires them. Do not add a cache for this small pilot without a read bottleneck. Document extraction and LLM calls can be slow: the foundation owner must choose a bounded background-job mechanism and status/polling contract before these paths are implemented. For the hackathon, prefer the smallest reliable option; a durable queue can be added if the chosen deployment supports it.

### Shared implementation layout (implemented)

```text
backend/
  app/
    main.py
    component1/            Component 1
      policies/            intake, extraction, identity, classification, queries
      recommendations/     deterministic ranking, persistence, routes
    component2/            left empty for Component 2 claims module (this branch)
    shared/                reusable foundation for all components
      api/                 health routes
      core/                settings, errors, logging, middleware
      db/                  engine, session, shared base/models
      jobs/                durable queue and worker
      providers/           OpenRouter and Sarvam adapters + fakes
      storage/             private local file storage
      voice/               shared voice routes
      deps.py, factory.py, files.py
  alembic/                 authoritative migrations
  postman/                 importable collection + local environment
  tests/
    unit/
    integration/
data/
  assura_prototype.sql     synthetic bootstrap/reference dump
```

The module directories and shared startup files must be agreed before branch work. The feature branches should not both edit `main.py`, common settings, or the same migration.

## 3. Shared interfaces and data ownership

### Component 1 owns

- Policy upload, file validation/storage, extraction and OCR orchestration.
- Policy grouping/classification, clause traceability, category completeness, summaries.
- Rider behaviour input/updates and policy-catalogue recommendation ranking.
- Reads/writes: `rider_behavior_profiles`, `insurance_products`, `rider_policies`, `policy_documents`, `document_pages`, `policy_clauses`, `policy_category_status`, `policy_summaries`, `recommendation_runs`, `policy_recommendations`.

### Component 2 owns

- Voice/text incident intake, claim state transitions, claim-specific follow-up prompts.
- Evidence upload metadata and readiness checklist.
- Claim-to-policy matching and versioned readiness reports.
- Final local claim logging and audit trail; no provider handoff.
- Reads: shared rider and policy data. Writes: `voice_sessions`, `voice_turns`, `claims`, `claim_evidence`, `claim_policy_assessments`, `claim_readiness_reports`.

### Shared seams (freeze before feature branches)

- `OpenRouterClient.generate_structured(task, instructions, payload, response_model) -> response_model`: provider errors/timeouts and invalid JSON are typed errors; caller supplies the task-specific response model. API keys and model names come from settings, never source code.
- `VoiceProvider.transcribe(audio, language) -> Transcript` and `VoiceProvider.synthesize(text, language, voice) -> AudioResult`: Sarvam adapter implements the interface; feature modules do not call Sarvam directly.
- Shared `PolicyContextReader.get_rider_policies(rider_id) -> list[PolicyContext]` gives claims a stable, source-cited view of policy terms without importing Component 1 internals. Provide a fake for isolated claims tests.
- Shared errors: validation (4xx), not found (404), conflict/state transition (409), provider unavailable (502/503), unexpected failure (500). Do not return provider secrets or stack traces.
- All routes use `/api/v1`; JSON keys are snake_case; IDs are UUIDs; dates are ISO-8601; amounts are INR; uploads use multipart form data.
- Every read/write is scoped to a rider and verifies that the referenced policy, document, or claim belongs to that rider.

### Proposed route contracts

Component 1:

- `POST /api/v1/policies/documents` — multipart upload + rider ID/name; returns document ID and processing status.
- `GET /api/v1/policies/documents/{document_id}` — extraction/classification status and safe metadata.
- `GET /api/v1/riders/{rider_id}/policies` — policy list and summary metadata.
- `GET /api/v1/policies/{policy_id}` — policy summary, category status, clauses with source references.
- `PUT /api/v1/riders/{rider_id}/behavior` — validated behaviour profile.
- `POST /api/v1/recommendations` — rider ID; returns ranked products, fit rationale, factors, and data-quality caveat.

Component 2:

- `POST /api/v1/voice/transcriptions` and `POST /api/v1/voice/syntheses` — shared Sarvam adapter; no browser UI is included in this phase.
- `POST /api/v1/claims/intake` — rider ID, text or transcript, source channel; creates/updates a draft claim and returns structured profile plus follow-up questions.
- `GET /api/v1/claims/{claim_id}` — rider-scoped claim and status.
- `POST /api/v1/claims/{claim_id}/evidence` — multipart evidence upload and metadata.
- `POST /api/v1/claims/{claim_id}/assess` — run matching/readiness assessment; return report ID/version and status.
- `GET /api/v1/claims/{claim_id}/readiness` — latest readiness report and source references.
- `POST /api/v1/claims/{claim_id}/log` — validate minimum intake, persist `logged_at`, set status to `logged`; this does not contact an insurer.

Finalize OpenAPI request/response models and async job status details during the foundation task before endpoint implementation. These route names are the starting contract, not permission to change shared schemas unilaterally.

## 4. Execution stages and branch plan

### Stage A — Shared foundation on `main` (owner/integrator)

1. Confirm the route, table, provider, job-status, and error contracts with Sanket.
2. Bootstrap the Python backend, settings, FastAPI app, PostgreSQL connection/session, health endpoints, formatting/lint/test commands.
3. Establish Alembic strategy against `data/assura_prototype.sql`; document the canonical schema source and seed workflow. Do not silently drift ORM/migrations from the dump.
4. Implement typed OpenRouter and Sarvam interfaces/adapters with timeouts, safe errors, and fake adapters for tests.
5. Choose the smallest suitable background-job mechanism for document/LLM work and define status/polling semantics. Avoid introducing Kafka; document any loss/retry tradeoff.
6. Add shared schemas/errors and the `PolicyContextReader` interface/fake. Merge and tag the common base before parallel work starts.

### Stage B — Parallel component branches

- Sanket branches from the common base to `feature/component-1-policy`; follow `.devin/TASKS_COMPONENT_1.md`.
- You branch from the same common base to `feature/component-2-claims`; follow `.devin/TASKS_COMPONENT_2.md`.
- Keep changes in the owned module, its tests, and its independently named migrations. Avoid common app startup, settings, shared contracts, or the other module.
- Keep each branch runnable against the shared foundation with fake providers for unit tests.

### Stage C — Review and merge to `main`

1. Each owner runs tests, lint/type checks, and PostgreSQL integration tests on a dedicated test database; opens a PR with migration/env/API notes.
2. Integrator reviews rider-data isolation, provider error handling, traceability, evidence/file safety, synthetic-data disclosures, and state transitions.
3. Merge Component 1 first, then Component 2, into the latest `main`; rebase/merge normally and resolve only owned files. Never force-push.
4. Integrator registers routers, applies migrations to a fresh local/test database, loads synthetic fixtures, and runs end-to-end flows across both modules.
5. Fix integration issues on the owning branch where practical, then merge follow-up commits. Do not begin frontend integration until backend acceptance criteria pass.

### Stage D — Backend acceptance walkthrough

1. Upload a digital policy and a scanned image; verify extraction method, page text, and stored status.
2. Retrieve all nine policy categories, including explicit missing-category status and page-cited clauses.
3. Generate a rider-friendly summary and a behaviour-aware recommendation list with synthetic/unverified claim-rate caveats.
4. Create a claim from text and from a Sarvam transcript; verify structured details and missing follow-up questions.
5. Attach evidence, match against the rider's policies, create a readiness report, add evidence, and generate a new report version.
6. Log the claim in Assura and verify that no insurer API/network submission occurred.
7. Verify isolation by trying another rider's document, policy, evidence, and claim IDs.

## 5. Quality, deployment, and remaining risks

- Unit tests: pure policy/claim rules and Pydantic validation; use fake OpenRouter/Sarvam/storage adapters.
- Integration tests: migrations, repositories, ownership checks, transaction boundaries, and end-to-end HTTP routes against disposable PostgreSQL.
- External providers: test timeout, quota/rate limit, malformed JSON, low-confidence OCR, and unavailable-service behavior.
- Observability baseline: `/health/live`, `/health/ready`, request IDs, structured redacted logs, provider latency/error counts, document-processing failure counts, and claim-state transition logs.
- Deploy one API instance and one worker for the hackathon; configure secrets via environment; document backup/restore and a manual rollback. Add replicas/failover before production.
- No cache unless measurements reveal a read-heavy hot path; if introduced, define TTL/invalidation.
- Product/legal accuracy is not yet established: insurer terms, product eligibility, claim-rate sources, DPDP consent handling, and regulatory review must be validated before real riders use this beyond a demo.

## 6. Current system-design diagnostic

Current readiness score: **4/10** (`round(3 passed / 8 × 10)`). The project has functional scope, a pilot-based rough load estimate, and a PostgreSQL vertical-first strategy. The following diagnostic rows are not yet satisfied by implementation:

- Redundancy: add database backups/restore drills and service/database failover before production.
- Cache: no cache is planned for the low-volume prototype; add one only if measured read-heavy access warrants it, with TTL and invalidation.
- Async queue: choose and implement durable/retryable processing for slow OCR/LLM jobs, or explicitly accept and document the prototype's weaker background-job guarantee.
- Monitoring/alerting: implement metrics, redacted logs, traces/correlation IDs, and actionable thresholds.
- Deployment: define staging, deployment/rollback steps, health gates, and production secrets management.