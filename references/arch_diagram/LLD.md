# Assura — Low-Level Design

**Document status:** Implementation baseline with a proposed local-Ollama LLM
provider seam  
**Repository scope:** `frontend/`, `backend/`, `data/`, and `references/`  
**Last reviewed:** 2026-12-20

> This document describes the current implementation unless a section is
> explicitly labelled **Proposed**. The project is a local prototype. It is not
> a production insurance decision system: it does not authenticate riders,
> submit claims to insurers, or decide coverage or approval.

## 1. Purpose and design goals

Assura gives delivery riders one local application for:

1. Understanding policy documents they provide, with source-page provenance.
2. Viewing deterministic, explainable recommendations based on a rider-provided
   behaviour profile.
3. Preparing an incident record, organizing evidence, and reviewing an
   AI-assisted readiness report against the rider's own policy records.
4. Optionally recording that prepared package locally in Assura.

Design goals:

- Keep all business workflows behind typed service interfaces and HTTP schemas.
- Keep policy text, extracted claims, and evidence linked to their provenance.
- Treat model output as untrusted input: validate schemas, identifiers, clauses,
  and citations before persistence.
- Make uploads, retries, and claim intake idempotent where possible.
- Keep the recommendation score deterministic; never use claim-rate data in the
  score.
- Never represent “not found in supplied documents” as proof that a term is
  absent from a complete policy.
- Preserve a clean seam between workflow code and external AI/voice providers.
- Make the current single-machine deployment straightforward to run and test.

## 2. Scope and non-goals

### In scope

- React + TypeScript web application.
- FastAPI backend with Component 1 (policy understanding and recommendations),
  Component 2 (claim preparation), and shared infrastructure.
- PostgreSQL persistence managed by Alembic migrations.
- Local private filesystem storage for uploaded documents and evidence.
- A durable SQL-backed queue and one in-process worker thread.
- Provider adapters for structured LLM calls and voice transcription/synthesis.
- Synthetic data for local demonstrations.

### Explicitly out of scope

- Production identity, authentication, authorization, or consent-management
  infrastructure.
- Insurer, broker, payment, or claims-submission integrations.
- Binding coverage decisions, approval predictions, or legal/insurance advice.
- Verification of uploaded evidence.
- Multi-instance job processing guarantees, managed queues, or production object
  storage.
- Vector search/embeddings in the current implementation.
- Ollama integration in the current implementation. The provider design for it
  is specified in §12 as a proposed next step.

## 3. System context and component boundaries

```mermaid
flowchart LR
    Rider[Rider / local demo user]
    UI[React + TypeScript frontend]
    API[FastAPI application]
    DB[(PostgreSQL)]
    FS[(Private local file storage)]
    JOB[SQL job table + single worker]
    LLM[Structured LLM provider\nCurrent: OpenRouter]
    VOICE[Voice provider\nCurrent: Sarvam]
    OCR[Tesseract OCR]

    Rider --> UI
    UI -->|JSON, multipart, X-Rider-Id| API
    API --> DB
    API --> FS
    API --> JOB
    JOB --> DB
    JOB --> LLM
    JOB --> OCR
    API --> LLM
    API --> VOICE
    API -->|readiness / API responses| UI
```

### Responsibility map

| Layer | Responsibility |
|---|---|
| `frontend/src/App.tsx` | Dashboard, policy desk, coverage options, navigation, connection status, and shared UI state. |
| `frontend/src/claims/ClaimWorkflow.tsx` | Claim intake, corrections, evidence upload, assessment polling, report display, and local logging confirmation. |
| `frontend/src/api.ts` | API origin, demo rider ID, request headers, response decoding, and typed frontend API methods. |
| `backend/app/component1/policies/` | Policy upload, extraction, identity grouping, clause classification, summaries, rider-scoped queries, and behaviour profiles. |
| `backend/app/component1/recommendations/` | Pure deterministic ranking plus persisted recommendation runs. |
| `backend/app/component2/` | Claim intake, corrections, evidence, policy matching, readiness synthesis, lifecycle, audit events, and local logging. |
| `backend/app/shared/` | Settings, database sessions, error contracts, request IDs, logging, storage, jobs, health, and provider protocols/adapters. |
| `backend/alembic/` | Authoritative incremental PostgreSQL schema history. |
| `data/assura_prototype.sql` | Standalone schema-compatible seed data for the local demo. |

`backend/app/shared/factory.py:create_app(...)` is the composition root. It
constructs the database session factory, storage, provider adapters, extraction
pipeline, services, queue, worker, middleware, error handlers, and routers. The
factory accepts test doubles so tests do not require live providers.

## 4. Runtime and deployment topology

The documented local topology has one process per service:

- Vite development server at `http://localhost:5173`.
- FastAPI/Uvicorn at `http://127.0.0.1:8000`.
- PostgreSQL 16+ on localhost.
- Local storage rooted at `backend/var/storage`.
- One API process hosting one background worker thread.
- Provider traffic to OpenRouter and Sarvam in the current implementation.

The browser sends API traffic directly to FastAPI. Vite does not proxy the API.
The backend permits only explicit CORS origins configured through
`ASSURA_CORS_ORIGINS`; wildcard CORS is not intended.

```mermaid
sequenceDiagram
    participant B as Browser
    participant V as Vite frontend
    participant A as FastAPI
    participant P as PostgreSQL
    participant W as SQL job worker
    participant S as Local storage
    participant M as LLM / voice provider

    B->>V: Load application
    B->>A: Health and rider-scoped API requests
    A->>P: Query or persist data
    A->>S: Save/read opaque storage keys
    A->>P: Enqueue durable work
    W->>P: Claim job using lease
    W->>S: Read document/evidence as required
    W->>M: Structured model call
    W->>P: Persist validated result and job state
    B->>A: Poll processing/readiness status
```

## 5. Application startup and shared request handling

1. `backend/app/main.py` calls `create_app()`.
2. `Settings` reads `ASSURA_*` environment variables and `backend/.env`.
3. The factory builds a SQLAlchemy engine with connection pre-ping and a
   sessionmaker (`autoflush=False`, `expire_on_commit=False`).
4. The factory creates local storage and the default OpenRouter/Sarvam adapters.
5. Services are injected into `app.state`; routers resolve them through FastAPI
   dependencies.
6. If SQL jobs are enabled, application lifespan starts one `JobWorker` thread
   and stops it during shutdown.
7. `RequestContextMiddleware` validates or generates `X-Request-Id`, logs
   method/path/duration/status, and returns the request ID in the response.
8. Shared exception handlers convert known application, validation, HTTP, and
   unexpected failures into the safe JSON error envelope.

Error envelope:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed.",
    "details": {},
    "request_id": "..."
  }
}
```

Unexpected errors expose a generic message, not a stack trace. Validation error
details contain field locations and messages but not submitted values. Provider
adapters log operational metadata, not request/response bodies or credentials.

## 6. End-to-end workflow A — policy understanding (Component 1)

### 6.1 Upload and deduplication

1. The frontend submits `multipart/form-data` containing `file`, `rider_id`, and
   optionally a document name or explicit policy ID.
2. The route reads at most `ASSURA_MAX_UPLOAD_BYTES + 1` bytes and closes the
   upload stream.
3. `PolicyIntakeService` verifies the rider and optional policy ownership.
4. File validation checks non-empty content, size, extension, declared MIME type,
   and file signature. Supported formats are PDF, DOCX, JPG/JPEG, and PNG.
5. The backend calculates SHA-256. A duplicate for the same rider returns the
   existing document; a database uniqueness constraint handles concurrent
   duplicate requests.
6. The original bytes are saved using a generated opaque key such as
   `policies/{rider_id}/{document_id}.{ext}`. The user-supplied filename is
   metadata only.
7. In a transaction, the backend creates the `policy_documents` record and
   enqueues `process_policy_document`. On failure, written files/queued work are
   cleaned up where possible.
8. New uploads return `202 Accepted`; duplicates return `200 OK`.

### 6.2 Extraction and provenance

`DocumentExtractor` is format-specific:

- **PDF:** use `pypdf` to read native text page-by-page. If a page has fewer than
  `ASSURA_MIN_NATIVE_TEXT_CHARS` alphanumeric characters, render it with
  `pypdfium2` and send the PNG to Tesseract.
- **DOCX:** extract text in document order. Explicit page breaks create logical
  pages; table rows are represented as `cell | cell`. Physical printed page
  layout is not reconstructed.
- **JPG/JPEG/PNG:** OCR as one page.
- Each page stores text, page number, extraction method, and optional OCR
  confidence. Page/document limits and `ASSURA_MAX_PAGE_CHARS` are enforced.
- Pages with insufficient text or OCR confidence are retained for provenance
  but not sent for classification. If no page is usable, processing fails with a
  typed extraction error.

### 6.3 Policy identity and grouping

`RegexPolicyIdentityExtractor` extracts only explicitly labelled identity
fields (policy number, insurer, policyholder, policy name). It does not infer
missing values. When no explicit policy ID is supplied:

- Existing policies are grouped by `(rider_id, policy_number)`.
- Otherwise, a new policy is created with explicit pending/unknown placeholders.
- When a policy already exists, only placeholders are filled; confirmed identity
  fields are not overwritten.
- Rider-provided corrections use `PATCH /policies/{policy_id}`.

### 6.4 Clause classification and summary

`PolicyProcessingService` uses three commit phases:

1. **Claim job:** mark the document `extracting`, clear old error state, update
   start time and attempt count; commit.
2. **Extract/group:** extract pages, replace the document's page rows, attach or
   create a rider-owned policy, mark `extracted`; commit.
3. **Classify/summarize:** replace that document's clause rows idempotently,
   classify usable pages, refresh all nine category status rows, upsert the
   summary, mark `classified`; commit.

The fixed categories are `coverage`, `exclusions`, `coverage_limits`,
`sub_limits`, `eligibility`, `waiting_periods`, `claim_conditions`,
`required_documents`, and `definitions`.

The LLM proposes typed JSON only. Before persistence, the backend:

- Requires an allowed category.
- Normalizes whitespace and validates that `original_text` is a substring of the
  normalized source page.
- Drops unsupported/duplicate clauses and enforces per-page clause limits.
- Stores source page/document references with the clause.
- Writes an explicit category status for all nine categories; absent content is
  worded “Not found in provided documents.”

Summary generation receives only extracted clauses and missing-category labels.
When the provider fails, a deterministic fallback is generated from saved
clauses. Provider/model metadata is recorded on the summary. No summary may
claim that a rider is covered or that a claim will be approved.

### 6.5 Policy upload sequence

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API as Policy route
    participant I as PolicyIntakeService
    participant DB as PostgreSQL
    participant FS as Private storage
    participant Q as SQL queue/worker
    participant X as Extractor/OCR
    participant L as Structured LLM

    UI->>API: POST /policies/documents (multipart)
    API->>I: upload(rider, file, metadata)
    I->>I: Validate signature, MIME, size; SHA-256
    I->>DB: Check rider/policy and duplicate
    I->>FS: Save under generated storage key
    I->>DB: Insert document + process job (transaction)
    API-->>UI: 202 + document_id
    Q->>DB: Lease process job
    Q->>FS: Read original bytes
    Q->>X: Extract pages + OCR fallback
    Q->>DB: Persist pages, identity, policy link
    Q->>L: Classify each usable page; summarize clauses
    Q->>Q: Validate output and source spans
    Q->>DB: Persist clauses/categories/summary; classified
    UI->>API: GET /policies/documents/{id}
    API-->>UI: Status, page count, methods, safe error
```

## 7. End-to-end workflow B — recommendations (Component 1)

1. The rider's behaviour profile is loaded or replaced through the rider-scoped
   behaviour routes. It records observation days, shift hours, night/rain/high
   risk-area exposure, bandh exposure, and the profile source.
2. `RecommendationService` loads active catalogue products and the rider's
   current policy coverage.
3. `ranking.py` computes a pure deterministic suitability score and rationale.
   The documented score is:

   ```text
   40
   + 30 × behaviour_fit(coverage_type, behaviour)
   + 20 if no existing cover of this type, otherwise 6
   + max(0, 5 − monthly_premium_inr / 100)
   + (5 if waiting_period_days == 0,
      otherwise max(0, 5 − waiting_period_days / 7))
   ```

4. Existing products are excluded. Results are ordered by score descending,
   coverage gap, lower premium, then product code.
5. The run snapshots the input profile and persists the run/items for later
   retrieval.
6. Claim-rate evidence is display-only, explicitly labelled by its source basis,
   and does not influence score.

The catalogue in the seed file is synthetic demonstration data, not verified
insurance products or actuarial evidence.

## 8. End-to-end workflow C — ClaimGuard (Component 2)

### 8.1 Text intake

1. Browser sends a description, language code, source channel, `X-Rider-Id`, and
   a required `Idempotency-Key`.
2. Schema validation normalizes text/language. Backend checks rider existence
   and granted consent before saving incident information.
3. A SHA-256 fingerprint is calculated from normalized request data. Reusing the
   same rider/key and same request returns the existing claim; reusing the key
   with different data returns `409 idempotency_key_reused`.
4. The structured LLM extracts only explicit facts into `ClaimProfile`: incident
   type/summary/time/location, coordinates, income loss, injury/damage,
   involved parties, work context, available evidence, missing details, and
   follow-up questions.
5. Pydantic validates the model response. Unknown values stay null or are listed
   as missing; the backend does not silently infer them.
6. Claim row and audit event are committed together; response includes a claim
   ID, status, profile, and `Location` header.

### 8.2 Voice intake

- Direct voice intake validates language, non-empty audio, upload limit, rider
  consent, and idempotency before transcription.
- The injected `VoiceProvider` (currently Sarvam) transcribes the audio.
- Malformed transcript/confidence is rejected. Confidence below
  `ASSURA_SARVAM_MIN_CONFIDENCE` returns `422`.
- Transcript is processed as claim intake; voice session/turn metadata is stored.
  Raw uploaded audio is not persisted by the claim-intake flow.
- The separate `/voice/transcriptions` route returns a transcript only and does
  not save a voice-session record.

### 8.3 Correction and evidence

- `PATCH /claims/{claim_id}` accepts only supported structured fields; it
  re-extracts with prior profile/corrections, persists the corrected profile,
  invalidates the current assessment job, and moves review states back to
  `intake` where appropriate.
- Evidence supports PDF, DOCX, JPG/JPEG, PNG, JSON, and UTF-8 TXT. Validation
  checks size, extension, declared MIME, and signature/content.
- Evidence SHA-256 deduplicates uploads per claim. Files are stored under
  generated opaque keys. Metadata starts with `verification_status=pending`;
  upload does not imply evidence verification.
- The checklist combines incident-type suggestions with requirements derived
  from cited `required_documents` clauses. Suggestions are not represented as
  policy requirements. If policy terms are unavailable, checklist status is
  `unknown`.
- If database persistence fails after a file write, the storage object is
  removed where possible.

### 8.4 Matching and readiness

1. `POST /claims/{id}/assess` calculates a canonical SHA-256 fingerprint over
   the claim/profile/evidence and all rider-owned policy context.
2. If the latest report has the same fingerprint, it is returned. If an
   equivalent job is already pending/running, its status is returned instead of
   enqueuing duplicate work.
3. Otherwise, a durable `process_claim_assessment` job is inserted and the API
   returns `202 Accepted` with a job ID/location for polling.
4. The worker reads only policies belonging to the current rider via
   `PolicyContextReader`. It calls the structured model with bounded incident
   data and clauses.
5. The model must return one decision for every supplied policy ID, with a
   supported outcome and supplied clause IDs only. Required evidence must cite
   a `required_documents` clause.
6. Deterministic guards override model outcomes for expired/cancelled policy
   status, dates outside policy period, or missing coverage clauses. Fit scores
   are relative indices: potential match 80, uncertain 50, unlikely 20. They are
   not success/approval probabilities.
7. Evidence checklist and readiness band are computed deterministically. The
   model produces a short narrative from validated profile, checklist,
   assessments, and citations.
8. The backend rejects adjudicative language, rechecks the fingerprint before
   commit, saves versioned assessments/report and an audit event, then updates
   claim state. If inputs changed while processing, the job is superseded.
9. Browser polls `GET /claims/{id}/readiness`. Any correction or new evidence
   changes the fingerprint and makes the old report stale; prior versions remain
   available in the database.

Readiness bands: `needs_information`, `potentially_ready_for_review`, or
`no_matching_policy`. The report has no success-likelihood percentage.

### 8.5 State transitions and local log

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> intake: accepted intake
    intake --> evidence_needed: evidence/report identifies gaps
    intake --> ready_for_review: assessment complete
    evidence_needed --> intake: rider correction
    evidence_needed --> ready_for_review: refreshed assessment
    ready_for_review --> intake: rider correction
    ready_for_review --> evidence_needed: refreshed assessment with gaps
    intake --> logged: explicit rider action
    evidence_needed --> logged: explicit rider action
    ready_for_review --> logged: explicit rider action
    logged --> closed
```

`logged` means recorded inside Assura only. It causes no insurer, broker,
payment, or external claim submission. Logged/closed claims are not editable.

### 8.6 Claim preparation sequence

```mermaid
sequenceDiagram
    participant UI as ClaimWorkflow
    participant API as Claims routes
    participant S as ClaimsService
    participant L as LLM / voice provider
    participant DB as PostgreSQL
    participant Q as SQL queue/worker
    participant PC as PolicyContextReader
    participant FS as Private storage

    UI->>API: POST /claims/intake + idempotency key
    API->>S: Validate rider/consent
    S->>L: Extract profile to strict schema
    S->>DB: Persist claim + event
    API-->>UI: Claim ID + profile
    UI->>API: PATCH corrections / POST evidence
    API->>FS: Save validated evidence
    API->>DB: Persist evidence metadata + event
    UI->>API: POST /claims/{id}/assess
    API->>DB: Persist fingerprinted job
    API-->>UI: 202 + job/status URL
    Q->>DB: Lease assessment job
    Q->>PC: Load rider-owned policy contexts
    Q->>L: Structured match + narrative
    Q->>Q: Validate IDs, citations, policy dates, guardrails
    Q->>DB: Persist versioned assessments/report/events
    UI->>API: GET readiness (poll)
    API-->>UI: Status + source-cited report
    UI->>API: POST /claims/{id}/log (explicit confirmation)
    API->>DB: Transition to locally logged
```

## 9. HTTP API reference

All application routes except health use `ASSURA_API_PREFIX` (default
`/api/v1`). JSON uses snake_case, UUID identifiers, ISO-8601 timestamps, and a
shared error envelope. All normal rider-owned resources require `X-Rider-Id`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health/live` | Process liveness only. |
| `GET` | `/health/ready` | Database and storage readiness. |
| `POST` | `/api/v1/policies/documents` | Upload/deduplicate policy document; `202` new, `200` duplicate. |
| `GET` | `/api/v1/policies/documents/{document_id}` | Get extraction/classification state and safe error. |
| `POST` | `/api/v1/policies/documents/{document_id}/retry` | Requeue a failed/incomplete policy document. |
| `GET` | `/api/v1/riders/{rider_id}/policies` | Rider-scoped policy list with pagination. |
| `GET` | `/api/v1/policies/{policy_id}` | Policy summary, category statuses, clauses, and provenance. |
| `PATCH` | `/api/v1/policies/{policy_id}` | Rider-confirmed identity/status/date corrections. |
| `GET` / `PUT` | `/api/v1/riders/{rider_id}/behavior` | Read or replace behaviour profile. |
| `POST` | `/api/v1/recommendations` | Generate and persist deterministic recommendation run. |
| `GET` | `/api/v1/recommendations/{run_id}` | Retrieve a rider-scoped run. |
| `POST` | `/api/v1/voice/transcriptions` | Transcribe audio without claim persistence. |
| `POST` | `/api/v1/voice/syntheses` | Synthesize text to audio. |
| `POST` | `/api/v1/claims/intake` | Idempotent text/transcript claim intake. |
| `POST` | `/api/v1/claims/intake/voice` | Transcribe audio and create claim intake. |
| `GET` | `/api/v1/claims/{claim_id}` | Retrieve rider-owned claim and evidence metadata. |
| `PATCH` | `/api/v1/claims/{claim_id}` | Correct supported incident profile fields. |
| `POST` | `/api/v1/claims/{claim_id}/evidence` | Validate, deduplicate, and privately store evidence. |
| `POST` | `/api/v1/claims/{claim_id}/assess` | Return or enqueue readiness assessment. |
| `GET` | `/api/v1/claims/{claim_id}/readiness` | Poll job state and retrieve latest report. |
| `POST` | `/api/v1/claims/{claim_id}/log` | Explicitly log package locally. |

### Request invariants

- `X-Rider-Id` must parse as UUID. A mismatch between path/body rider and header
  is rejected; resources owned by another rider return `404` to avoid disclosure.
- Policy upload accepts an optional header but rejects a mismatch with multipart
  `rider_id`.
- Claim intake requires `Idempotency-Key` (1–100 chars). The key is unique per
  rider and bound to a normalized request fingerprint.
- Evidence and policy uploads are bounded by `ASSURA_MAX_UPLOAD_BYTES`.
- CORS allows only configured origins, methods, and headers. Current methods are
  GET/POST/PUT/PATCH; allowed headers include Content-Type, Idempotency-Key,
  X-Rider-Id, and X-Request-Id.

## 10. Persistence model

PostgreSQL is the source of truth. Alembic migrations are authoritative; do not
edit a deployed schema manually or mark migrations applied without verification.
UUID identifiers are used throughout; JSON/JSONB stores profiles, provider
assessment payloads, and event details.

| Table | Contents / key relationships |
|---|---|
| `riders` | Rider identity, language, consent status/timestamp. Shared parent for rider-owned data. |
| `rider_behavior_profiles` | One profile per rider; exposure values and source. |
| `insurance_products` | Synthetic or explicitly labelled product catalogue. |
| `rider_policies` | Rider-owned policy identity/status/dates; unique rider + policy number. |
| `policy_documents` | Upload metadata, opaque storage key, hash, status, attempts, timestamps, safe error. |
| `document_pages` | Per-document page text, method, confidence, page number. |
| `policy_clauses` | Category, normalized verbatim source text, explanation, source page and policy. |
| `policy_category_status` | One row per fixed category per policy; explicit found/not-found wording. |
| `policy_summaries` | Plain-language summary and provider/model metadata. |
| `recommendation_runs` | Persisted request snapshot, profile snapshot, generation timestamp, caveats. |
| `policy_recommendations` | Ranked products, suitability score, rationale, gaps, labelled evidence. |
| `voice_sessions` / `voice_turns` | Claim voice session and transcript turns; not used by standalone transcription route. |
| `claims` | Original description, structured profile, incident fields, lifecycle, idempotency and job pointer. |
| `claim_evidence` | Metadata, opaque storage key, type, verification status, content SHA-256. |
| `claim_policy_assessments` | Versioned per-policy assessment, score, rationale, citations, factors. |
| `claim_readiness_reports` | Versioned report, readiness band, factors, missing evidence, actions, input fingerprint. |
| `claim_events` | Append-only lifecycle/audit event rows with actor and safe metadata. |
| `background_jobs` | Durable pending/running/succeeded/failed work, payload, retry, lease and error label. |

Important uniqueness/integrity rules include:

- Unique policy document content per rider.
- Unique claim intake idempotency key per rider.
- Unique evidence content hash per claim.
- Unique assessment per claim/policy/version and rank per claim/version.
- Unique readiness report per claim/version and per source job.
- Database checks for status enums, date order, numeric ranges, evidence types,
  storage-key shape, and report readiness bands.

### Migrations

- `0001_initial_schema`: initial rider, policy, recommendation, voice, job, and
  claim schema.
- `0002_processing_and_jobs`: document processing metadata and durable job table.
- `0003_component2_tracking`: claim idempotency and job pointers, evidence
  hashes, assessment/report versioning/fingerprints, and claim audit events.

Seed SQL is intended for a fresh, dedicated demo database. Do not rerun it on a
database that already contains demo or user data unless the script's behavior
has been checked.

## 11. Job processing and retry semantics

`SqlJobQueue` uses the `background_jobs` table. Enqueue occurs in the same DB
transaction as the resource change where possible. One worker thread polls at
`ASSURA_JOB_POLL_INTERVAL_SECONDS`.

Job lifecycle:

1. Worker selects the earliest due pending job or a running job whose lease is
   stale.
2. PostgreSQL uses `FOR UPDATE SKIP LOCKED` when claiming work, then the worker
   commits the lease/status/attempt increment before executing the handler.
3. Success marks the row succeeded.
4. `PermanentJobError` fails without retry.
5. Other failures use the exception's retryable flag; retry delay is
   `ASSURA_JOB_RETRY_BACKOFF_SECONDS × attempt`, up to the configured attempt
   limit. Expired leases allow recovery after a process crash.
6. Payloads contain identifiers and fingerprints, not uploaded binary content.

The queue is durable across process restarts but intentionally modest:
single-threaded throughput, no distributed scheduler, no dead-letter service,
and no autoscaling. `InlineJobQueue` is used in tests.

## 12. LLM, voice, and Ollama design

### 12.1 Current provider boundary

Business logic depends on the `OpenRouterClient` protocol:

```text
generate_structured(task, instructions, payload, response_model) -> Pydantic model
```

The current `HttpOpenRouterClient`:

- Calls `/chat/completions` using configured model/base URL and a secret API key.
- Requests JSON-object output at temperature zero.
- Applies timeout and bounded retries for timeouts, transport failures, HTTP 429,
  and provider 5xx errors.
- Converts malformed JSON or Pydantic validation failures into typed errors.
- Does not log provider bodies, prompts, secrets, policy clauses, or transcripts.

Policy classification, summary generation, claim-profile extraction, policy
matching, and readiness narrative generation all use this seam. Recommendation
ranking does not call an LLM.

### 12.2 Proposed Ollama integration (not implemented)

For the discussed GTX 1650 Ti / 16 GB RAM development machine:

- First text-only model to evaluate: `qwen3:4b` Q4_K_M; smaller footprint leaves
  more room for runtime/context memory.
- Vision-capable quality trial: `qwen3.5:4b-q4_K_M`; approximately 3.3 GB model
  download and likely tight on a 4 GB GPU once context/runtime memory is included.
- Keep context at 4K–8K initially, one concurrent generation, and send relevant
  extracted page/clause chunks rather than entire policies. A model's advertised
  long context is not equivalent to available VRAM.
- Compare `qwen3:8b` only as a slower/offloaded evaluation candidate; it exceeds
  dedicated VRAM and competes with Windows/backend memory.

Recommended implementation:

1. Introduce a provider-neutral `StructuredLLMClient` protocol (or preserve the
   existing protocol name during migration).
2. Implement `OllamaStructuredClient` in `backend/app/shared/providers/`.
   Prefer Ollama's local `/api/chat` structured `format`/JSON-schema capability,
   or its OpenAI-compatible endpoint if response semantics are tested.
3. Set `stream=false`, bounded request timeout, configured model name, and
   strict Pydantic response validation. Never accept model-provided IDs/citations
   without the existing domain validation.
4. Add explicit settings such as `ASSURA_LLM_PROVIDER`, `ASSURA_OLLAMA_BASE_URL`,
   `ASSURA_OLLAMA_MODEL`, and timeout/context options. Keep current provider
   selection explicit; do not repurpose the OpenRouter API key as an Ollama
   credential.
5. Select the adapter in `create_app()` and inject it into the existing
   classifiers, intake service, and assessment processor. Keep unit tests on
   fakes and add Ollama contract tests with mocked HTTP.
6. Record provider/model metadata on generated summaries/reports. Avoid logging
   prompts, extracted text, claim details, responses, or local server secrets.
7. Build an evaluation corpus of permitted, de-identified policies and claim
   scenarios. Score exact field extraction, citation validity, unsupported
   facts, schema validity, latency, and memory use before selecting a default.

Do not treat Ollama JSON mode as a correctness guarantee: keep schema validation,
clause substring checks, rider-scope checks, deterministic policy-date/status
checks, citation allow-lists, non-adjudicative language checks, and human review.

Ollama provides text/vision inference, not the current STT/TTS contract. Keep
Sarvam for voice unless a separate local `VoiceProvider` implementation is
designed and tested (for example, Whisper-compatible STT and a separately
selected TTS engine). `bge-m3` is an optional future multilingual embedding
model if vector retrieval is introduced; the current app does not use embeddings
or a vector database.

## 13. Frontend behavior and state

- The frontend reads `VITE_API_BASE_URL` and `VITE_RIDER_ID` from its private
  local `.env`; defaults target localhost and the synthetic demo rider.
- The API client adds `X-Rider-Id` to requests, JSON content type except for
  `FormData`, and `Idempotency-Key` for claim intake.
- `ApiError` preserves safe message, HTTP status, application code, and request
  ID. UI renders API/offline/provider errors instead of claiming writes worked.
- Dashboard loads health/policy data and displays labelled synthetic demo
  records when API reads are unavailable; write operations are not simulated.
- Claim descriptions, transcripts, and active claim state are held in page
  memory, not browser local storage or URLs. A full reload does not restore the
  active claim because there is no claim-list route.
- Assessment view polls the backend until completion; correction/evidence changes
  can stale the current report.
- Local logging requires explicit confirmation and is clearly distinguished from
  insurer submission.

## 14. Security, privacy, and safety controls

### Implemented prototype controls

- Rider-scoped resource queries and consistent 404 behavior for other riders'
  resources.
- Consent check before claim details are persisted.
- Extension, MIME, signature, encoding, upload-size, and content-hash checks.
- Opaque generated storage keys and root-confined local file storage; path
  traversal is rejected.
- Safe typed API errors and request IDs.
- Structured logs limited to operational metadata; no raw document/claim text,
  evidence, provider payloads, credentials, or database URLs.
- In-memory frontend claim state and no claim data in URLs/local storage.
- Model output is schema-validated and citations are validated against the
  supplied rider-owned policy context.
- Explicit synthetic-data, missing-document, uncertainty, and no-adjudication
  caveats.

### Production gaps (must be resolved before real rider data)

- `X-Rider-Id` is a caller-supplied prototype scope header, not authentication.
- No production authorization model, abuse controls, or rate limiting is
  provided by the prototype.
- Local file storage has no production backup, encryption-at-rest, retention,
  malware scanning, or lifecycle controls.
- Consent collection/revocation is only represented in demo schema/guards; a
  production consent and data-deletion process is required.
- Single-process worker and local database/storage are not a high-availability
  deployment.
- Synthetic demo products/claim rates must never be treated as real-world data.
- Human verification of policy facts, citations, and claim evidence remains
  required; no model output is an insurer decision.

## 15. Configuration and local setup

### Prerequisites

- Python 3.12.
- PostgreSQL 16+ and `psql`.
- Node.js 20+ as stated in the frontend README (verify the installed Node
  version against the frontend lockfile's engine requirements).
- Tesseract on `PATH` only for scanned/image OCR; native-text PDFs do not require
  it.
- Ollama only after the proposed provider integration is implemented.

### Backend

From `backend/`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Configure a dedicated local PostgreSQL role/database and
`ASSURA_DATABASE_URL`. Keep provider keys only in the ignored backend `.env`.
Then, from `backend/`:

```powershell
alembic upgrade head
psql -U assura_dev -h localhost -d assura_dev -v ON_ERROR_STOP=1 -f ..\data\assura_prototype.sql
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Check `http://127.0.0.1:8000/health/live`,
`http://127.0.0.1:8000/health/ready`, and `/docs`.

### Frontend

From `frontend/`:

```powershell
npm ci
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
npm run dev
```

Open `http://localhost:5173`. Never put backend/provider secrets in frontend
environment variables; Vite variables prefixed `VITE_` are browser-visible.

### Important environment settings

| Setting group | Key settings |
|---|---|
| App | `ASSURA_ENVIRONMENT`, `ASSURA_API_PREFIX`, `ASSURA_LOG_LEVEL`, `ASSURA_CORS_ORIGINS` |
| Database | `ASSURA_DATABASE_URL`, `ASSURA_DATABASE_ECHO` |
| Files/limits | `ASSURA_STORAGE_ROOT`, `ASSURA_MAX_UPLOAD_BYTES`, `ASSURA_MAX_DOCUMENT_PAGES`, `ASSURA_MAX_PAGE_CHARS` |
| OCR | `ASSURA_TESSERACT_CMD`, `ASSURA_OCR_MIN_CONFIDENCE`, `ASSURA_MIN_NATIVE_TEXT_CHARS`, `ASSURA_PDF_RENDER_DPI` |
| Current LLM | `ASSURA_OPENROUTER_API_KEY`, `ASSURA_OPENROUTER_BASE_URL`, `ASSURA_OPENROUTER_MODEL`, timeout/retry/app URL |
| Current voice | `ASSURA_SARVAM_API_KEY`, `ASSURA_SARVAM_BASE_URL`, STT/TTS options, confidence threshold |
| Jobs | `ASSURA_JOBS_ENABLED`, poll interval, max attempts, lease seconds, retry backoff |
| Frontend | `VITE_API_BASE_URL`, `VITE_RIDER_ID` |

The complete current backend variable list/defaults lives in
`backend/.env.example`. The proposed Ollama settings in §12 are not current
configuration until implemented.

## 16. Testing and quality strategy

### Backend

- Unit and API tests use SQLite and injected fake providers/storage/queue; no
  live OpenRouter, Sarvam, PostgreSQL, or Tesseract is required for the fast
  suite.
- Optional integration tests use a dedicated disposable PostgreSQL database;
  the integration fixture resets its `public` schema, so it must never point at
  a database with data to preserve.
- Tests cover upload validation/deduplication/cleanup, OCR and extraction
  boundaries, identity grouping, clause provenance, retry/backoff, policy scope,
  deterministic recommendations, claim idempotency/lifecycle, evidence
  validation, assessment fingerprints, citations, guardrails, and shared errors.

```powershell
python -m pytest
ruff check app tests alembic/env.py
ruff format --check app tests alembic/env.py
mypy app
```

### Frontend

Vitest/jsdom and React Testing Library cover API client behavior, representative
policy/recommendation screens, claim workflows, evidence, readiness polling,
error handling, and local-only logging. Tests mock `fetch`; live credentials are
not required.

```powershell
npm test -- --run
npm run typecheck
npm run build
```

### Proposed Ollama acceptance tests

- Every Pydantic response schema validates under the configured quantized model.
- Unsupported clause text is dropped; malformed/unknown IDs and citations fail
  closed.
- Repeatability and deterministic temperature/settings are measured.
- Model latency and peak system/GPU memory are recorded at 4K and 8K context.
- Provider unavailable, timeout, malformed JSON, and partial output paths produce
  safe typed errors/retries.
- A human-labelled evaluation set measures extraction correctness and false
  unsupported coverage claims before local model replacement is accepted.

## 17. Known limitations and documentation alignment

- The root, backend, and Component 2 READMEs describe the combined Component 1 +
  Component 2 prototype.
- The current `backend/app/component2/` code contains the claim workflows
  described in this document. Some statements in
  `backend/app/component1/README.md` still say Component 2 is empty/out of scope;
  that subsection is stale relative to the current source tree and should not be
  read as the current implementation boundary.
- Provider output quality, OCR quality, policy completeness, and synthetic seed
  data limit the reliability of the displayed information.
- Model-generated extraction or summaries are not guaranteed accurate;
  original source pages remain the authoritative material.
- A successful “local log” means only that Assura persisted an internal record.

## 18. End-to-end methodology summary

```text
Policy document
  -> validate/signature/hash
  -> save private original + durable job
  -> extract native text / OCR page by page
  -> persist page text, method, confidence
  -> identify/group policy without inventing fields
  -> structured clause proposals
  -> validate category and verbatim source span
  -> persist clauses + all category statuses + summary
  -> rider reviews and corrects
  -> deterministic recommendations from profile/catalogue

Claim incident
  -> consent + idempotency checks
  -> text or voice transcription
  -> strict structured incident profile
  -> rider reviews/corrects facts
  -> evidence signature/hash validation + private storage
  -> durable assessment job + canonical input fingerprint
  -> load rider-owned policies and citations only
  -> structured policy match
  -> deterministic status/date checks and evidence checklist
  -> validate citations/guardrails + versioned readiness report
  -> rider reviews source pages and missing items
  -> explicit local-only log action
```

The safe system boundary is: models may organize and explain supplied
information; domain code validates it; riders review it; and Assura never
represents preparation output as a coverage or insurer decision.
