# Assura backend

FastAPI backend for the Assura prototype. It contains both backend components:
Component 1 handles policy document intake, page-provenance extraction (including
OCR fallback), policy understanding, and deterministic behaviour-aware
recommendations; Component 2 handles incident intake, private evidence capture,
policy matching, readiness reports, and local claim logging. Shared voice
endpoints and injectable structured-LLM/Sarvam adapters are used across the modules.

Out of scope: React screens, insurer claim submission, payment processing, and
binding coverage or approval decisions.

> **Prototype warning:** all catalogue products, prices, and claim-rate figures
> in `../data/assura_prototype.sql` are **synthetic demo data**, not verified
> insurer data. Explanations and rankings are preparation aids, not insurer
> decisions, coverage guarantees, or legal/insurance advice.

## Stack

- Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, PostgreSQL 16+
- `pypdf` / `pypdfium2` / `pytesseract` / `python-docx` for extraction
- Shared Ollama-first structured LLM chain for policy clauses, claim
  intake/matching, and readiness synthesis; optional Groq/OpenAI fallback
- Shared Sarvam adapter for speech-to-text and text-to-speech
- Single durable SQL job queue with one background worker thread

## Layout

```
backend/
  app/
    main.py              uvicorn entrypoint
    component1/          Component 1: policy understanding + recommendations
      README.md          Component 1 architecture, flows, API, and guardrails
      policies/          file validation, extraction, identity, classification,
                         intake, processing, queries, router, schemas
    recommendations/   deterministic ranking, persistence, router, schemas
    component2/        claim intake, evidence, policy context, readiness, lifecycle
    shared/              reusable foundation/contracts for all components
      api/               health endpoints
      core/              config, errors, logging, middleware
      db/                SQLAlchemy base, models, sessions
      jobs/              job interfaces, durable queue, worker
      providers/         structured LLM chain, Sarvam, typed errors, fakes
      storage/           local private file storage
      voice/             shared voice router
      deps.py            FastAPI dependencies and rider scope helpers
      factory.py         create_app(...) dependency wiring
      files.py           filename sanitisation helper
  alembic/               authoritative schema migrations
  postman/               importable Postman collection + local environment
  tests/
    conftest.py          shared fixtures and fake adapters
    unit/                fast isolated unit + API tests (SQLite)
    integration/         PostgreSQL integration tests (opt-in)
```

Component 1-specific documentation is in
[`app/component1/README.md`](app/component1/README.md), with an editable
architecture diagram at
[`../references/arch_diagram/Assura_Component1.drawio`](../references/arch_diagram/Assura_Component1.drawio).

## Set up and run the backend

These instructions use Windows PowerShell. Create a **dedicated local
development database** for Assura. Do not use a database that contains data you
care about. For scanned PDFs and images, install the Tesseract executable and
put it on `PATH`; ordinary text PDFs and the rest of the API work without it.

### 1. Check prerequisites

Install Python 3.12, PostgreSQL 16+, and the PostgreSQL command-line client.
Make sure the PostgreSQL service is running.
From the repository root, verify Python and `psql` are available:

```powershell
python --version
psql --version
```

### 2. Create the Python environment

Run these commands from the repository root:

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

If you already have `backend/.env`, the conditional copy leaves it untouched.
Edit that file locally; never commit provider keys or database passwords.

### 3. Create a dedicated development database

If you already have an **empty, dedicated** Assura development database, skip
the SQL creation below and point `ASSURA_DATABASE_URL` at it. Otherwise, connect
to your local PostgreSQL server:

```powershell
psql -U postgres -h localhost -d postgres
```

At the `psql` prompt, create a role and database for this prototype, then exit:

```sql
CREATE ROLE assura_dev LOGIN PASSWORD 'assura_dev_password';
CREATE DATABASE assura_dev OWNER assura_dev;
\q
```

These are example local credentials; choose your own. If the role or database
already exists, do not drop it or rerun the creation commands. Use a new
dedicated database if you are unsure about its contents. In `backend/.env`, set
the matching connection URL:

```dotenv
ASSURA_DATABASE_URL=postgresql+psycopg://assura_dev:assura_dev_password@localhost:5432/assura_dev
```

If your password contains reserved URL characters, URL-encode it in the
connection string.

### 4. Configure providers and browser access

Install and start Ollama. Assura defaults to the locally installed
`qwen2.5:3b` model for structured policy classification and claim intake; use
`ASSURA_OLLAMA_MODEL` to override it with another installed model. The smaller
default is intended to keep the local demo responsive while preserving
structured output validation.

For a first-time Ollama setup, install Ollama and run `ollama pull qwen2.5:3b`.
If Ollama is not already running as a background service, start it with
`ollama serve`. `ASSURA_OLLAMA_MAX_RETRIES` defaults to `0`, avoiding a second
full local-model timeout; hosted providers retain
`ASSURA_LLM_MAX_RETRIES`. The local request timeout remains
`ASSURA_LLM_TIMEOUT_SECONDS` (45 seconds by default).

Cloud fallback is disabled by default. To try it, set
`ASSURA_LLM_CLOUD_FALLBACK_ENABLED=true` and configure `ASSURA_GROQ_API_KEY`,
`ASSURA_GROQ_MODEL`, `ASSURA_OPENAI_API_KEY`, and `ASSURA_OPENAI_MODEL`.
Fallback order is Groq then OpenAI; OpenAI is paid and is reached only if
Ollama and Groq fail. Enable cloud fallback only in local demo mode and only
with synthetic data. The backend rejects cloud fallback outside
`ASSURA_ENVIRONMENT=local`, but the flag cannot determine whether inputs are
synthetic. Keep all provider keys in `backend/.env`, never in frontend config.
New generated summaries and readiness reports store the actual provider and
model. Existing demo/history records labeled `openrouter` are left unchanged.

Set `ASSURA_SARVAM_API_KEY` to test speech transcription and synthesis. Voice
defaults use Saaras `saaras:v4` in transcribe mode and Bulbul `bulbul:v3` with
the `shubh` speaker for synthesis; choose a speaker supported by the selected
TTS model. Health checks, the seeded policy register, and deterministic
recommendations can be tested without provider credentials. Keep
`ASSURA_JOBS_ENABLED=true` for document and claim assessment processing.

For the integrated local frontend, allow both Vite development origins:

```dotenv
ASSURA_CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173","http://localhost:5174","http://127.0.0.1:5174"]
```

The example backend environment already contains these CORS origins. Only
configured origins are accepted; do not replace them with a wildcard.
`Idempotency-Key` is allowed because browser claim intake uses it.

### 5. Apply migrations and seed the demo data

Keep working from `backend/`, with the virtual environment active:

```powershell
alembic upgrade head
psql -U assura_dev -h localhost -d assura_dev -v ON_ERROR_STOP=1 -f ..\data\assura_prototype.sql
```

The database must be empty before the first migration. If Alembic reports that
tables already exist while no revision is recorded, stop and use a fresh
development database; do not drop tables or run `alembic stamp head` blindly.
If your database has already been migrated and seeded, skip this step; do not
load the seed file again. It contains synthetic demo records, including rider
`10000000-0000-4000-8000-000000000001`, whose consent is granted.

### 6. Start the API and check it

Start the backend from `backend/`:

```powershell
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Keep this terminal open. In another PowerShell terminal, check the service:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health/live
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

Open `http://127.0.0.1:8000/docs` for the interactive API explorer. Structured
logs are written to the terminal and the rotating file configured by
`ASSURA_LOG_FILE` (default `backend/var/logs/assura.jsonl`).

### Environment variables

All settings use the `ASSURA_` prefix and are read from the environment or
`backend/.env`. Never commit real values; `.env.example` documents every knob.

| Area | Variables |
| --- | --- |
| App | `ASSURA_ENVIRONMENT`, `ASSURA_LOG_LEVEL`, `ASSURA_LOG_FILE`, `ASSURA_LOG_MAX_BYTES`, `ASSURA_LOG_BACKUP_COUNT`, `ASSURA_API_PREFIX`, `ASSURA_CORS_ORIGINS` |
| Database | `ASSURA_DATABASE_URL` (`postgresql+psycopg://...`), `ASSURA_DATABASE_ECHO` |
| Storage and limits | `ASSURA_STORAGE_ROOT`, `ASSURA_MAX_UPLOAD_BYTES`, `ASSURA_MAX_DOCUMENT_PAGES`, `ASSURA_MAX_PAGE_CHARS` |
| OCR | `ASSURA_TESSERACT_CMD`, `ASSURA_OCR_MIN_CONFIDENCE`, `ASSURA_MIN_NATIVE_TEXT_CHARS`, `ASSURA_PDF_RENDER_DPI` |
| Structured LLM | `ASSURA_OLLAMA_BASE_URL`, `ASSURA_OLLAMA_MODEL`, `ASSURA_OLLAMA_MAX_RETRIES`, `ASSURA_LLM_CLOUD_FALLBACK_ENABLED`, `ASSURA_GROQ_API_KEY`, `ASSURA_GROQ_MODEL`, `ASSURA_OPENAI_API_KEY`, `ASSURA_OPENAI_MODEL`, `ASSURA_LLM_TIMEOUT_SECONDS`, `ASSURA_LLM_MAX_RETRIES`, `ASSURA_LLM_RETRY_MAX_DELAY_SECONDS` |
| Sarvam | `ASSURA_SARVAM_API_KEY`, `ASSURA_SARVAM_BASE_URL`, `ASSURA_SARVAM_TIMEOUT_SECONDS`, `ASSURA_SARVAM_MIN_CONFIDENCE`, `ASSURA_SARVAM_STT_MODEL`, `ASSURA_SARVAM_TRANSLATION_MODEL`, `ASSURA_SARVAM_TTS_MODEL`, `ASSURA_SARVAM_TTS_SPEAKER` |
| Jobs | `ASSURA_JOBS_ENABLED`, `ASSURA_JOB_POLL_INTERVAL_SECONDS`, `ASSURA_JOB_MAX_ATTEMPTS`, `ASSURA_JOB_LEASE_SECONDS`, `ASSURA_JOB_RETRY_BACKOFF_SECONDS` |

For local browser testing, set the allowed Vite origins in `backend/.env` and
restart the API:

```dotenv
ASSURA_CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173","http://localhost:5174","http://127.0.0.1:5174"]
```

Only explicitly configured origins are accepted. The CORS middleware allows
`Content-Type`, `X-Rider-Id`, `X-Request-Id`, and `Idempotency-Key`; the latter
is required for text and direct-voice claim intake. Do not replace the origin
list with a wildcard.

## Manual claim smoke test

Run this after the API is ready and Ollama is running with its configured model.
The seeded demo rider below has consent granted. Use the same headers for every
request, and keep the generated idempotency key when retrying this one intake.
For cloud fallback tests, enable the local-only flag and use synthetic payloads.

In a second PowerShell terminal:

```powershell
$riderId = "10000000-0000-4000-8000-000000000001"
$headers = @{
    "X-Rider-Id" = $riderId
    "Idempotency-Key" = "manual-$([guid]::NewGuid())"
}
$body = @{
    description = "I slipped during a delivery shift and hurt my wrist."
    source_channel = "text"
    language_code = "en-IN"
} | ConvertTo-Json

$claim = Invoke-RestMethod `
    -Method Post `
    -Uri "http://127.0.0.1:8000/api/v1/claims/intake" `
    -Headers $headers `
    -ContentType "application/json" `
    -Body $body
$claim | ConvertTo-Json -Depth 8
$claimId = $claim.claim_id
```

Request a readiness assessment and poll until it finishes:

```powershell
$assessment = Invoke-RestMethod `
    -Method Post `
    -Uri "http://127.0.0.1:8000/api/v1/claims/$claimId/assess" `
    -Headers $headers

while ($assessment.assessment_status -in @("pending", "running")) {
    Start-Sleep -Seconds 1
    $assessment = Invoke-RestMethod `
        -Method Get `
        -Uri "http://127.0.0.1:8000/api/v1/claims/$claimId/readiness" `
        -Headers $headers
}
$assessment | ConvertTo-Json -Depth 12
```

Review the report and its policy citations. To record the package locally in
Assura, run:

```powershell
Invoke-RestMethod `
    -Method Post `
    -Uri "http://127.0.0.1:8000/api/v1/claims/$claimId/log" `
    -Headers $headers
```

This last request changes the claim's local Assura status only. It does not
send anything to an insurer. Evidence upload and voice intake examples are in
[`app/component2/README.md`](app/component2/README.md). Avoid live provider
requests if you do not want to use provider quota.

## Authentication and rider scope (prototype)

There is no full authentication system in this prototype. Every rider-scoped
Component 1 and Component 2 route requires an `X-Rider-Id: <uuid>` header;
health routes are exempt. Rules:

- Path `rider_id` must match `X-Rider-Id`, otherwise `403 rider_scope_mismatch`.
- Upload takes a multipart `rider_id` form field; if `X-Rider-Id` is sent it
  must match the form value (`403`), and the rider must exist (`404`).
- Documents, policies, behaviour profiles, and recommendation runs belonging to
  another rider return `404` to avoid leaking their existence.
- Recommendation requests may include `rider_id` in the JSON body only if it
  matches the header.

Errors use a consistent envelope:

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

## Routes

All application routes are under `/api/v1` (configurable via
`ASSURA_API_PREFIX`).

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/v1/policies/documents` | Upload PDF, DOCX, JPG/JPEG, or PNG (multipart `file`, `rider_id`, optional `document_name`, `rider_name`, `policy_id`). `202` queued, `200` if duplicate content for that rider. |
| `GET` | `/api/v1/policies/documents/{document_id}` | Processing status, page count, extraction methods, safe error, attempts. |
| `POST` | `/api/v1/policies/documents/{document_id}/retry` | Re-queue a failed/incomplete document (`202`; `200` if classified synchronously in inline mode). |
| `GET` | `/api/v1/riders/{rider_id}/policies` | Rider-scoped policy list with pagination (`limit`, `offset`) and nine-category coverage map. |
| `GET` | `/api/v1/policies/{policy_id}` | Policy identity, summary, all nine category statuses, clauses with page/document provenance. |
| `PATCH` | `/api/v1/policies/{policy_id}` | Rider correction of policy number/insurer/name/policyholder/status/dates. |
| `PUT` | `/api/v1/riders/{rider_id}/behavior` | Create/replace behaviour profile with explicit source and observation window. |
| `GET` | `/api/v1/riders/{rider_id}/behavior` | Read the current behaviour profile. |
| `POST` | `/api/v1/recommendations` | Generate and persist a deterministic recommendation run (`201`). |
| `GET` | `/api/v1/recommendations/{run_id}` | Retrieve a stored recommendation run (rider-scoped). |
| `POST` | `/api/v1/voice/transcriptions` | Shared voice transcription (multipart `file`, optional `language`). |
| `POST` | `/api/v1/voice/syntheses` | Shared voice synthesis (`text`, `language_code`, optional `speaker`), returns audio bytes. |
| `POST` | `/api/v1/claims/intake` | Create a claim from text or an existing transcript; accepts `Idempotency-Key`. |
| `POST` | `/api/v1/claims/intake/voice` | Transcribe audio through the shared `VoiceProvider`, persist the claim voice session and turns. |
| `GET` | `/api/v1/claims/{claim_id}` | Rider-scoped claim profile, evidence metadata, and assessment status. |
| `PATCH` | `/api/v1/claims/{claim_id}` | Correct extracted incident fields; invalidates any previous readiness result. |
| `POST` | `/api/v1/claims/{claim_id}/evidence` | Upload private evidence (PDF, DOCX, JPG/JPEG, PNG, JSON, TXT); retries deduplicate by SHA-256. |
| `POST` | `/api/v1/claims/{claim_id}/assess` | Queue or run a rider-owned policy/readiness assessment; no probability of approval is returned. |
| `GET` | `/api/v1/claims/{claim_id}/readiness` | Poll status and retrieve the latest versioned report with policy citations. |
| `POST` | `/api/v1/claims/{claim_id}/log` | Transactionally log the prepared claim in Assura only; never submits to an insurer. |

See [`app/component2/README.md`](app/component2/README.md) for claim request
examples, status behavior, evidence rules, and the readiness disclaimer.

### Example: upload and inspect a policy

```bash
curl -X POST http://localhost:8000/api/v1/policies/documents \
  -H "X-Rider-Id: 11111111-1111-1111-1111-111111111111" \
  -F rider_id=11111111-1111-1111-1111-111111111111 \
  -F document_name="My delivery policy" \
  -F "file=@policy.pdf;type=application/pdf"
```

```json
{
  "document_id": "d9d0c6a0-6a6d-4bb0-9f55-0d6f4b1d2c11",
  "rider_id": "11111111-1111-1111-1111-111111111111",
  "policy_id": null,
  "status": "uploaded",
  "duplicate": false,
  "uploaded_at": "2026-01-01T10:00:00Z"
}
```

Poll `GET /api/v1/policies/documents/{document_id}` until `status` is
`classified` (or `failed`). The response then includes the linked `policy_id`.
Polling/statuses are `uploaded` → `extracting` → `extracted` → `classified`, or
`failed` with a safe `processing_error`.

A policy detail response has this shape (abridged):

```json
{
  "policy_id": "8f5d7f4e-1f84-4df2-8de5-4dc9e33f11aa",
  "rider_id": "11111111-1111-1111-1111-111111111111",
  "policy_number": "DEMO-POL-001",
  "insurer_name": "Demo General Insurance",
  "policy_name": "Rider Accident Basic",
  "policyholder_name": "Arjun Kumar",
  "status": "active",
  "start_date": "2026-01-01",
  "end_date": "2026-12-31",
  "premium_amount_inr": 299.0,
  "category_status": [
    {
      "category": "coverage",
      "label": "Coverage",
      "found_in_documents": true,
      "status_note": "Found in provided documents",
      "clause_count": 1
    },
    {
      "category": "coverage_limits",
      "label": "Coverage limits",
      "found_in_documents": false,
      "status_note": "Not found in provided documents",
      "clause_count": 0
    }
  ],
  "clauses": [
    {
      "clause_id": "2e1c...",
      "category": "coverage",
      "original_text": "Accidental injury during an eligible delivery shift may be covered up to the schedule limit.",
      "simplified_explanation": "Accidental injury on an eligible delivery shift may be covered.",
      "source": {
        "document_id": "d9d0c6a0-6a6d-4bb0-9f55-0d6f4b1d2c11",
        "document_name": "My delivery policy",
        "page_number": 1,
        "extraction_method": "native_pdf",
        "extraction_confidence": null
      }
    }
  ],
  "summary": {
    "summary_text": "...",
    "important_coverage": ["..."],
    "important_exclusions": ["..."],
    "important_conditions": ["..."],
    "model_provider": "ollama",
    "model_name": "your-installed-model",
    "generated_at": "2026-01-01T10:00:05Z",
    "disclaimer": "..."
  },
  "documents": [
    {
      "document_id": "d9d0c6a0-6a6d-4bb0-9f55-0d6f4b1d2c11",
      "document_name": "My delivery policy",
      "original_filename": "policy.pdf",
      "detected_format": "pdf",
      "status": "classified",
      "uploaded_at": "2026-01-01T10:00:00Z"
    }
  ],
  "disclaimer": "..."
}
```

`category_status` always contains all nine categories in fixed order: `coverage`,
`exclusions`, `coverage_limits`, `sub_limits`, `eligibility`, `waiting_periods`,
`claim_conditions`, `required_documents`, `definitions`. Missing categories are
reported as `Not found in provided documents` and are never phrased as "not
covered".

### Example: behaviour profile and recommendations

```bash
curl -X PUT http://localhost:8000/api/v1/riders/11111111-1111-1111-1111-111111111111/behavior \
  -H "Content-Type: application/json" \
  -H "X-Rider-Id: 11111111-1111-1111-1111-111111111111" \
  -d '{
    "observation_days": 30,
    "average_shift_hours": 9.5,
    "night_shift_pct": 35,
    "rainy_shift_pct": 25,
    "high_risk_area_shift_pct": 40,
    "monthly_bandh_exposure": 3,
    "profile_source": "rider_reported"
  }'

curl -X POST http://localhost:8000/api/v1/recommendations \
  -H "Content-Type: application/json" \
  -H "X-Rider-Id: 11111111-1111-1111-1111-111111111111" \
  -d '{"limit": 5}'
```

Recommendation run response (abridged):

```json
{
  "run_id": "63d1a9f0-...",
  "rider_id": "11111111-1111-1111-1111-111111111111",
  "generated_at": "2026-01-01T10:05:00Z",
  "inputs_source": "rider_reported",
  "behavior_snapshot": {
    "observation_days": 30,
    "average_shift_hours": 9.5,
    "night_shift_pct": 35.0,
    "rainy_shift_pct": 25.0,
    "high_risk_area_shift_pct": 40.0,
    "monthly_bandh_exposure": 3,
    "profile_source": "rider_reported"
  },
  "caveats": [
    "The prototype product catalogue is synthetic demo data: prices, limits, waiting periods, and claim-rate figures are not verified insurer data."
  ],
  "items": [
    {
      "rank": 1,
      "product_id": "...",
      "product_code": "SYN-ACC-01",
      "insurer_name": "Demo Insurer A",
      "product_name": "...",
      "coverage_type": "accident",
      "description": "...",
      "monthly_premium_inr": 199.0,
      "coverage_limit_inr": 300000.0,
      "waiting_period_days": 7,
      "eligible_conditions": ["..."],
      "exclusions": ["..."],
      "suitability_score": 73.5,
      "rationale": "Ranked #1 for a rider reported profile...",
      "coverage_gaps_addressed": ["No accident cover found in your uploaded policies"],
      "claim_rate_evidence": {
        "claim_rate_pct": 87.0,
        "basis": "synthetic_demo",
        "note": "Synthetic demo figure: not verified insurer data and not a predictor of claim approval."
      }
    }
  ]
}
```

`inputs_source`/`profile_source` are one of `rider_reported` (default when the
rider saves their own profile), `partner_platform` (consented platform data), or
`synthetic_demo` (seeded demo profile, explicitly caveated).

## Processing pipeline and guardrails

### Intake, validation, and storage

- Accepted formats: PDF, DOCX, JPG/JPEG, PNG. Validation checks extension,
  declared MIME type, and magic bytes/signature; mismatches, unsupported files,
  empty files, and files above `ASSURA_MAX_UPLOAD_BYTES` are rejected.
- Files are stored privately under `ASSURA_STORAGE_ROOT` using generated opaque
  keys `policies/{rider_id}/{document_id}.{ext}`. User-supplied paths are never
  used for storage. Files are not served by a public static route.
- Uploads are idempotent per rider by SHA-256 of content (`content_sha256`):
  re-uploading identical bytes returns the existing document with `200` and
  `duplicate: true`; new content returns `202` with `duplicate: false`.
- Rider, policy grouping link, display name, original filename, detected format,
  MIME type, storage key, timestamps, and status are persisted in
  `policy_documents`.

### Extraction and page provenance

- **PDF:** digital text is extracted natively per page first. Any page whose
  native text has fewer than `ASSURA_MIN_NATIVE_TEXT_CHARS` alphanumeric
  characters is rendered with `pypdfium2` at `ASSURA_PDF_RENDER_DPI` and sent to
  Tesseract OCR; only those pages are OCR'd. Page records in `document_pages`
  store page number, method (`native_pdf` or `ocr`), text, and OCR confidence
  when available. Encrypted/corrupt/empty/paginated-over-limit PDFs fail with a
  typed error rather than being silently classified.
- **DOCX:** `python-docx` walks paragraphs and tables in document order. DOCX
  has no reliable physical page numbers, so the convention is: explicit page
  breaks (`w:type="page"` / `w:lastRenderedPageBreak`) start a new **logical**
  page; if there are no breaks the whole document is logical page 1. Tables are
  appended to the current logical page as rows formatted `cell | cell | cell`.
  Recorded method is `docx_parser`.
- **Images:** JPG/JPEG/PNG are OCR'd as a single page with method `ocr` and
  confidence when Tesseract reports it.
- **OCR availability:** Tesseract is a system binary, not a Python package. If
  it is missing, documents requiring OCR fail with a safe failure message and
  can be retried via `POST /api/v1/policies/documents/{id}/retry` after
  installing it (or setting `ASSURA_TESSERACT_CMD`). Unit tests inject fake OCR
  and renderer adapters, so they run without Tesseract.

### Identification and grouping

- Policy number, insurer, policyholder, and policy name are identified from
  extracted page text. Placeholder values such as `XXXX`, `UNKNOWN`, or `N/A`
  are treated as missing. Uncertain fields stay explicitly unknown (for example
  `Unknown Insurer`) and can be corrected with `PATCH /api/v1/policies/{id}`.
- A document attaches to an explicitly supplied `policy_id` (validated as owned
  by the rider) or is grouped with an existing rider policy only when there is
  sufficient identifying evidence (e.g. matching policy number/insurer). If no
  sufficient evidence exists, a pending policy record is created so the rider
  can review/correct it.

### Clause classification and summaries

- Each usable page is sent through the shared Ollama-first LLM client with a strict
  Pydantic response model for the nine categories. Returned `original_text` must
  be a verbatim (whitespace-normalised) substring of that page's text;
  unsupported/hallucinated clauses are dropped, duplicates removed, and clause
  counts capped.
- Every clause persists its category, exact original wording, plain-language
  explanation, and page/document extraction provenance. `policy_category_status`
  is refreshed to contain all nine categories with `found_in_documents` and an
  explicit note (`Not found in provided documents` for absent categories).
- The summary is generated from extracted facts only. If the LLM fails or
  returns malformed output, a deterministic template summary is stored instead,
  so policy detail still loads. `model_provider` / `model_name` record origin.
- Transient failures from local Ollama (`429`, `5xx`, timeouts) use the
  `ASSURA_OLLAMA_MAX_RETRIES` budget (zero by default). Hosted providers use
  `ASSURA_LLM_MAX_RETRIES`; the router then advances to the next eligible
  provider. Cloud fallback is opt-in and local-only. Missing
  local model configuration yields `llm_not_configured`; malformed output is
  rejected rather than stored as unsupported claims.

### Recommendations

- Ranking is a pure deterministic function (no LLM) over active catalogue
  products. Products the rider already holds are excluded, and coverage
  "gaps" are based on coverage types/categories found in uploaded policies.
- Suitability score (0–100):
  - base `40`
  - behaviour fit up to `30` (shift length, night share, rain share,
    high-risk-area share, bandh exposure by coverage type)
  - coverage-gap bonus `20` if the rider has no cover of that type, else `6`
  - premium component up to `5` (`5 - monthly_premium_inr / 100`, floored at 0)
  - waiting-period component up to `5` (`5` for 0 days, otherwise
    `5 - waiting_period_days / 7`, floored at 0)
- Ties break deterministically by gap status, premium, then product code.
- **Claim rates never affect the score.** Every returned item includes
  `claim_rate_evidence` with its basis; synthetic demo figures are labelled
  synthetic/unverified and are not predictors of claim approval. Runs and items
  are persisted in `recommendation_runs` and `policy_recommendations` and can be
  fetched by `GET /api/v1/recommendations/{run_id}`.

### Background jobs

- Uploads persist a `process_policy_document` job in `background_jobs` in the
  same transaction as the document row. With `ASSURA_JOBS_ENABLED=true` the
  FastAPI lifespan starts one daemon worker thread that polls for pending jobs.
- Job claiming uses `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL and a
  lease (`ASSURA_JOB_LEASE_SECONDS`): a job left `running` past its lease is
  reclaimed after a crash. Transient failures are retried with linear backoff
  (`ASSURA_JOB_RETRY_BACKOFF_SECONDS * attempts`) up to
  `ASSURA_JOB_MAX_ATTEMPTS`; permanent failures (e.g. malformed file) mark the
  job `failed` immediately.
- Document processing commits in three explicit transaction boundaries:
  1. mark `extracting` and increment attempts;
  2. extract pages, store them, attach/create the policy, mark `extracted`;
  3. classify pages, refresh clauses/category statuses/summary, mark
     `classified`.
  Failures mark the document `failed` with a safe message and never leave it
  marked `classified`.
- Tradeoff: a single-worker SQL queue is simple and survives restarts but is
  modest in throughput; it is intentional for the prototype.

## Testing with Postman

An importable collection and local environment are included under `postman/`:

- `postman/Assura_Component1.postman_collection.json`
- `postman/Assura_local.postman_environment.json`

Quick steps:

1. Start PostgreSQL, apply `alembic upgrade head`, load the seed SQL, and run
   `uvicorn app.main:app --reload --port 8000` from `backend/`.
2. In Postman choose **Import** and select both files, then select the
   **Assura Local** environment (top-right dropdown).
3. Start with **Health → Live / Ready**.
4. **Policies → Get seeded policy** works immediately with the seeded demo IDs.
5. To exercise the full upload pipeline, open **Policies → Upload policy
   document**, select a PDF/DOCX/JPG/PNG in the `file` form-data row, and click
   **Send**. Classification requires Ollama to be running with the model set in
   `.env` (without it the document moves to `failed` with `llm_not_configured`).
   The request test script saves `documentId` automatically; use **Get document
   status** to poll until `classified` (the background worker handles it when
   `ASSURA_JOBS_ENABLED=true`).
6. **Behaviour**, **Recommendations**, and **Guardrails** requests work without
   any LLM key; they use deterministic logic and deterministic profile data.
7. **Voice** requests require `ASSURA_SARVAM_API_KEY`; without it they return
   `voice_not_configured`.
8. Every request sends `X-Rider-Id`; change the environment's `riderId` to
   `riderId2` (or use the guardrail requests) to see `403`/`404` scoping errors.

The seeded IDs in the local environment are synthetic demo data:
`riderId = 10000000-0000-4000-8000-000000000001`,
`policyId = 30000000-0000-4000-8000-000000000001`,
`documentId = 40000000-0000-4000-8000-000000000001`,
`runId = 80000000-0000-4000-8000-000000000001`.

## Tests and quality checks

From `backend/`:

```powershell
python -m pytest
ruff check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py
ruff format --check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py
mypy app
```

Unit/API tests use an in-memory SQLite database and injected fake structured-LLM,
OCR, storage, voice, and policy-context adapters. They need **no live provider
credentials** and no PostgreSQL server. Coverage includes policy processing,
claim intake/corrections, voice failures, evidence validation/idempotency,
policy matching, report versions, lifecycle transitions, rider isolation,
dual-sink logging/redaction, job retries, and deterministic recommendations.

### PostgreSQL integration test

The integration test applies the Alembic migrations from scratch to a disposable
PostgreSQL database, exercises policy processing and claim assessment through
durable jobs, and checks PostgreSQL-only ownership/storage constraints.

```powershell
$env:ASSURA_TEST_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/assura_test"
python -m pytest -m integration
```

**Warning:** the test drops and recreates the `public` schema of the database in
`ASSURA_TEST_DATABASE_URL`. Use a dedicated disposable database only. Without
that environment variable the integration test is skipped.

## Limitations and notes

- Authentication is a prototype `X-Rider-Id` header, not production auth.
- No claim submission, payment, or insurer integration exists; the module never
  promises claim approval or coverage.
- Synthetic catalogue/claim-rate values must not be presented as verified
  real-world figures.
- OCR quality depends on the local Tesseract installation and the quality of the
  uploaded scan; low-confidence pages record their confidence and remain
  traceable to the page.
- DOCX logical pages are derived from explicit page breaks/table rows, not
  physical print layout.
- The shared voice endpoints require `ASSURA_SARVAM_API_KEY`; without it they
  return a typed `voice_not_configured` error rather than calling the provider.
- Logging is structured JSON to both stdout and `var/logs/assura.jsonl` by
  default, with rotation controlled by `ASSURA_LOG_MAX_BYTES` and
  `ASSURA_LOG_BACKUP_COUNT`. Files live under the ignored `backend/var/`
  directory when the app is started from `backend/`.
- Logs capture operational metadata only. Do not log rider names/phone numbers,
  incident descriptions, transcripts, policy clauses, evidence contents,
  credentials, provider payloads, or database URLs.
