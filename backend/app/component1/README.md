# Component 1 — Policy understanding & behaviour-aware recommendations

Component 1 turns a rider's uploaded insurance documents into traceable,
plain-language policy information and deterministic, behaviour-aware product
recommendations.

> **Architecture diagram:** [`references/arch_diagram/Assura_Component1.drawio`](../../../references/arch_diagram/Assura_Component1.drawio)
> — open in [draw.io](https://app.diagrams.net/) or the draw.io desktop app.
>
> **Prototype warning:** catalogue products, prices, waiting periods, and
> claim-rate figures in `../../../data/assura_prototype.sql` are **synthetic demo
> data**, not verified insurer data. Explanations and rankings are preparation
> aids — not insurer decisions, coverage guarantees, or legal/insurance advice.

## Scope

Owned by `app/component1/`:

- **Policies subdomain (`policies/`)** — document validation and private
  storage, per-rider duplicate detection, durable background processing,
  native/OCR text extraction, policy identity extraction and grouping,
  nine-category clause classification with verbatim source validation,
  plain-language summaries, rider-scoped policy queries/corrections, and rider
  behaviour profiles.
- **Recommendations subdomain (`recommendations/`)** — deterministic,
  explainable product ranking that persists each recommendation run and its
  items.

Explicitly out of scope on this branch:

- React/frontend screens and production authentication (`X-Rider-Id` is a
  prototype scope header).
- **Component 2 claims workflows.** `app/component2/` is intentionally empty;
  Component 2 tables remain in the shared schema for the separate owner.
- Claim submission to insurers, payments, or insurer integrations.

Shared infrastructure (`app/shared/`) provides settings, errors, structured
logging/middleware, SQLAlchemy sessions, durable jobs, file storage, provider
adapters, health routes, and voice routes. See
[`backend/README.md`](../../README.md) for the full-project setup, route
examples, environment variables, and Postman walkthrough.

## Package layout

```text
app/component1/
  policies/
    router.py          FastAPI routes: documents, retry, policies, behaviour
    schemas.py         Request/response Pydantic models
    models.py          ORM models: behaviour profile, products, policies,
                       documents, pages, clauses, category statuses, summary
    filetypes.py       Upload filename/MIME/magic-byte validation
    intake.py          PolicyIntakeService: dedupe, private save, job enqueue, retry
    processing.py      PolicyProcessingService: 3-phase durable pipeline
    extraction.py      PDF/DOCX/image extraction + OCR routing and adapters
    identity.py        Regex policy-identity extraction
    categories.py      The nine categories and status wording
    classification.py  ClauseClassifier + SummaryGenerator (structured LLM + checks)
    repository.py      Rider-scoped persistence helpers
    queries.py         PolicyQueryService: status, list/detail, patch, behaviour
    dependencies.py    FastAPI dependency helpers for Component 1 services
  recommendations/
    router.py          POST /recommendations, GET /recommendations/{run_id}
    schemas.py         Recommendation request/response models
    models.py          RecommendationRun + PolicyRecommendation ORM models
    service.py         RecommendationService: profile/catalogue/coverage I/O
    ranking.py         Pure deterministic scoring and rationale generation
```

## API surface

All routes are mounted under `ASSURA_API_PREFIX` (default `/api/v1`). Except for
health routes, every request requires `X-Rider-Id: <uuid>`; upload accepts the
header optionally but rejects a mismatch with the multipart `rider_id`.

| Method | Path | Behaviour |
| --- | --- | --- |
| `POST` | `/policies/documents` | Upload PDF, DOCX, JPG/JPEG, or PNG as multipart `file` + `rider_id` (+ optional `document_name`, `rider_name`, `policy_id`). New content → `202`; duplicate content for the same rider → `200` with `duplicate: true`. |
| `GET` | `/policies/documents/{document_id}` | Rider-scoped status, linked `policy_id`, page count, extraction methods, safe error, attempts and timestamps. |
| `POST` | `/policies/documents/{document_id}/retry` | Re-queue a failed/incomplete document (`202`; `200` if already classified synchronously in inline mode; `409 document_already_classified` when already done). |
| `GET` | `/riders/{rider_id}/policies` | Rider-scoped policy list with `limit`/`offset` and a nine-category coverage map. |
| `GET` | `/policies/{policy_id}` | Policy identity, summary, all nine category statuses, and clauses with document/page/extraction provenance. |
| `PATCH` | `/policies/{policy_id}` | Rider-confirmed corrections to policy number, insurer/name/policyholder, status, dates. Invalid date order returns `409 invalid_policy_dates`. |
| `PUT` | `/riders/{rider_id}/behavior` | Create or replace a behaviour profile (`observation_days`, shift hours, night/rain/high-risk percentages, bandh exposure, `profile_source`). |
| `GET` | `/riders/{rider_id}/behavior` | Read the stored behaviour profile (`404 behavior_profile_not_found` if absent). |
| `POST` | `/recommendations` | Generate and persist a deterministic ranked run (`201`); requires a stored behaviour profile (`409 behavior_profile_required`). |
| `GET` | `/recommendations/{run_id}` | Retrieve a stored run; rider-scoped (`404 recommendation_not_found` for another rider). |

Error responses use the shared safe envelope:

```json
{"error": {"code": "rider_scope_mismatch", "message": "...", "request_id": "..."}}
```

Rider-scope rules:

- Missing `X-Rider-Id` → `400 rider_id_required`.
- Malformed / whitespace-only header → `422 invalid_rider_id`.
- Path rider differs from header → `403 rider_scope_mismatch`.
- Another rider's policy/document/run → `404` (not disclosed).

## End-to-end flows

### 1. Upload and intake

`PolicyIntakeService.upload(...)` performs:

1. Verify the rider exists and, if an explicit `policy_id` is supplied, that it
   belongs to that rider.
2. Validate extension, declared MIME type, magic bytes/signature, non-empty
   content, and `ASSURA_MAX_UPLOAD_BYTES`.
3. Compute SHA-256 over the upload. Identical bytes from the same rider return
   the existing document (`200`, `duplicate: true`); the database enforces the
   per-rider content uniqueness constraint to handle races.
4. Save the bytes privately through `FileStorage` under an opaque generated key
   (`policies/{rider_id}/{document_id}.{ext}`).
5. In one transaction, create the `policy_documents` row and enqueue a durable
   `process_policy_document` job in `background_jobs`. A storage or database
   failure cleans up written files / queued work safely.

With `ASSURA_JOBS_ENABLED=true`, a single background worker thread polls the
durable SQL queue; `InlineJobQueue` can process jobs synchronously for tests.
Jobs are leased, retried with backoff on retryable failures, and marked
permanent failures immediately.

### 2. Processing pipeline

`PolicyProcessingService` runs three explicit commit phases:

1. **Claim** — mark the document `extracting`, record `processing_started_at`,
   increment `processing_attempts`. Already-`classified` documents are a no-op.
2. **Extract and group** — read stored bytes, extract pages, validate allowed
   extraction methods, replace stored `document_pages`, then either attach to
   an explicit rider-owned policy or extract policy identity and group by
   `(rider_id, policy_number)`. Only placeholder values (unknown insurer, pending
   name) are filled when joining an existing policy; confirmed fields are never
   overwritten. Commit as `extracted`.
3. **Classify and summarise** — skip low-confidence/empty pages, classify usable
   pages into the nine categories, validate every clause against page text,
   replace that document's clauses idempotently, refresh all nine
   `policy_category_status` rows, generate/upsert the policy summary, and mark
   the document `classified`.

Any failure marks the document `failed` with a safe `processing_error` and
never leaves it marked `classified`. Retry re-runs the pipeline; re-processing
does not duplicate clauses or category rows.

### 3. Extraction and identity

- **PDF:** native text pages use `pypdf`; pages without usable native text are
  rendered with `pypdfium2` and OCR'd with Tesseract (`pytesseract`, via
  `ASSURA_TESSERACT_CMD` or `PATH`).
- **DOCX:** logical pages are derived from explicit page breaks / rendered page
  breaks; tables become `cell | cell` rows on the current logical page.
- **Images (JPG/JPEG/PNG):** OCR as a single page.
- A page is usable when it has at least `ASSURA_MIN_NATIVE_TEXT_CHARS`
  alphanumeric characters and, when present, OCR confidence is at least
  `ASSURA_OCR_MIN_CONFIDENCE`. Skipped pages keep their confidence and
  provenance for traceability.
- `PolicyIdentityExtractor` captures only explicit labelled fields (policy
  number, insurer, policyholder, policy name). Missing identifiers stay
  placeholders (`Unknown Insurer`, `Uploaded Policy - Classification Pending`,
  `pending_review`) and can be corrected by `PATCH`.

### 4. Nine categories and clauses

The nine fixed categories are:

`coverage`, `exclusions`, `coverage_limits`, `sub_limits`, `eligibility`,
`waiting_periods`, `claim_conditions`, `required_documents`, `definitions`.

For every policy, all nine statuses are returned:

- Found → `found_in_documents: true`, note `Found in provided documents (N clause(s))`.
- Not found → `found_in_documents: false`, note exactly
  `Not found in provided documents`.

`original_text` is stored verbatim (whitespace-normalised) from the source page.
`ClauseClassifier` asks the shared local-first structured LLM client for strict
JSON per page and accepts a clause only if:

- its category is one of the nine;
- `original_text` is a verbatim normalised substring of that page's extracted
  text (otherwise the model claim is dropped);
- it is not a duplicate `(category, normalised original_text)`.

Per-page (`ASSURA_MAX_CLAUSES_PER_PAGE`) and summary-input
(`ASSURA_MAX_SUMMARY_CLAUSES`) caps limit pathological output. `SummaryGenerator`
uses the same Ollama-first chain for the plain-language summary and falls back
to a deterministic summary from extracted clauses if every eligible provider
fails; the actual provider/model are recorded. Cloud fallback is disabled by
default and may be enabled only in local demo mode with synthetic data. Missing
categories are described as not found in provided documents (never as proof
that terms are absent from the full policy).

### 5. Deterministic recommendations

`ranking.py` is pure, deterministic, and does **not** call an LLM. Claim-rate
numbers never affect the score.

Score (0–100):

```text
40
+ 30 × behaviour_fit(coverage_type, behaviour)
+ 20 if the rider has no existing cover of this type, else 6
+ max(0, 5 − monthly_premium_inr / 100)
+ (5 if waiting_period_days == 0 else max(0, 5 − waiting_period_days / 7))
```

- `behaviour_fit` maps shift length, night shifts, rainy shifts, high-risk-area
  exposure, and monthly bandh exposure into [0, 1] with coverage-type-specific
  weights (`income_protection`, `accident`, `hospitalization`,
  `vehicle_assistance`, `bundle`, default).
- Products the rider already holds (`product_id` present on their policies) are
  excluded.
- Sorting is deterministic: score descending, then new-coverage-gap first, then
  lower premium, then `product_code`.
- Each item carries a rationale, gaps addressed, behaviour fit, and a
  `claim_rate_evidence` object (`claim_rate_pct`, `basis`, and explicit note).
- Every run includes caveats that the catalogue/claim rates are synthetic demo
  data, not verified insurer statistics, not a prediction of claim approval,
  and not financial/legal/insurance advice. Runs snapshot the behaviour profile
  and persist `recommendation_runs` + `policy_recommendations` for later
  retrieval.

## Data model owned/used by Component 1

| Table | Purpose |
| --- | --- |
| `rider_behavior_profiles` | One profile per rider: observation window, exposure metrics, source. |
| `insurance_products` | Synthetic product catalogue with coverage type, premium, limit, waiting period, and labelled claim-rate basis. |
| `rider_policies` | Rider-owned policy identity, status, dates, optional product link; unique `(rider_id, policy_number)`. |
| `policy_documents` | Stored document metadata, format/MIME, private `storage_key`, status, content SHA-256, attempt/error/timestamps. |
| `document_pages` | Extracted page text, method (`native_pdf`, `docx_parser`, `ocr`, `vision_ocr`, `manual_demo`), confidence. |
| `policy_clauses` | Nine-category clause with verbatim `original_text` and `simplified_explanation`, linked to page + policy. |
| `policy_category_status` | Nine rows per policy with found flag and explicit status note. |
| `policy_summaries` | One plain-language summary per policy with key lists and provider/model metadata. |
| `recommendation_runs` / `policy_recommendations` | Persisted behaviour snapshot, ranked items, scores, rationale, and coverage gaps. |
| `background_jobs` (shared) | Durable queue rows for document processing. |

PostgreSQL schema comes from Alembic migrations in `backend/alembic/`; tests use
in-memory SQLite unless a disposable PostgreSQL URL is provided.

## Shared contracts and wiring

- `app.shared.factory.create_app(...)` injects settings, session factory,
  storage, extractor, provider clients, queue, and worker; tests swap in fakes
  without live credentials.
- `app.shared.deps` supplies DB sessions and `X-Rider-Id` scope dependencies.
- `app.shared.core.errors` defines typed errors and the safe error envelope;
  `middleware.py` attaches `X-Request-Id`, logs safely, redacts secrets, and
  returns the same envelope even for unexpected exceptions.
- `app.shared.providers.structured_llm.StructuredLLMClient` is the provider
  seam; the shared router applies Ollama -> optional Groq -> OpenAI failover,
  timeouts/retries, and strict Pydantic response validation.
- `app.shared.storage.base.LocalFileStorage` restricts access under
  `ASSURA_STORAGE_ROOT` and rejects traversal; PostgreSQL forbids Drive-style
  storage keys.
- `app.shared.jobs` provides the `JobQueue`/`JobWorker` contracts and durable SQL
  implementation.

Relevant environment variables (all `ASSURA_*`; see `backend/.env.example`):
`DATABASE_URL`, `STORAGE_ROOT`, `MAX_UPLOAD_BYTES`, `MAX_DOCUMENT_PAGES`,
`MAX_PAGE_CHARS`, `TESSERACT_CMD`, `OCR_MIN_CONFIDENCE`,
`MIN_NATIVE_TEXT_CHARS`, `PDF_RENDER_DPI`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`,
`LLM_CLOUD_FALLBACK_ENABLED`, `GROQ_API_KEY`, `GROQ_MODEL`, `OPENAI_API_KEY`,
`OPENAI_MODEL`, `LLM_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES`, `JOBS_ENABLED`,
`JOB_POLL_INTERVAL_SECONDS`, `JOB_MAX_ATTEMPTS`, `JOB_LEASE_SECONDS`,
`JOB_RETRY_BACKOFF_SECONDS`, `MAX_CLAUSES_PER_PAGE`, `MAX_SUMMARY_CLAUSES`.

## Running and testing

From `backend/`:

```powershell
# API (after alembic upgrade head and loading ../data/assura_prototype.sql)
uvicorn app.main:app --reload --port 8000

# Fast unit/API tests (no provider keys, no PostgreSQL, no Tesseract needed)
python -m pytest

# Quality checks
ruff check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py
ruff format --check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py
mypy app
```

PostgreSQL integration test (disposable database only — the test resets the
`public` schema):

```powershell
$env:ASSURA_TEST_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/assura_test"
python -m pytest -m integration
```

Manual API testing: import
[`backend/postman/Assura_Component1.postman_collection.json`](../../postman/Assura_Component1.postman_collection.json)
and
[`backend/postman/Assura_local.postman_environment.json`](../../postman/Assura_local.postman_environment.json),
select the **Assura Local** environment, and follow the Postman section in
[`backend/README.md`](../../README.md#testing-with-postman).

Tests cover upload validation, duplicate races/cleanup, retry conflicts,
native/OCR/DOCX extraction edge cases, policy identity/grouping, LLM output
validation and provider failures, nine-category statuses, verbatim clause
provenance, rider isolation, durable job retry/backoff, deterministic ranking
and caveats, recommendation persistence/scoping, shared middleware/errors/
storage/health, plus the full Component 1 + shared stack against PostgreSQL and
live HTTP.

## Guardrails to preserve

- Never fabricate policy identifiers or clause text; keep missing values
  explicit and correctable.
- Keep `Not found in provided documents` wording for absent categories.
- Keep claim-rate figures out of scores and keep synthetic/unverified caveats.
- Enforce rider scope on every policy/document/behaviour/recommendation access.
- Never log secrets or raw document/extracted text; keep error messages safe.
- Keep Component 2 code out of `app/component2/` on this branch.
