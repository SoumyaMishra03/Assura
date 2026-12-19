# Assura

Assura is a backend prototype assistant for delivery riders. It helps riders
understand their insurance policies and recommendations (Component 1), and
prepare and locally log claims with evidence and policy matching (Component 2).

## Repository contents

- `backend/` — FastAPI backend (Python 3.12, PostgreSQL, SQLAlchemy, Alembic).
  Source is organised into `app/component1/`, `app/component2/`, and
  `app/shared/`, plus migrations, tests, and an importable Component 1 Postman
  collection. See [`backend/README.md`](backend/README.md) for the full API,
  configuration, and test reference.
- `frontend/` — React + TypeScript web application for the policy desk and the
  integrated ClaimGuard workflow. See [`frontend/README.md`](frontend/README.md)
  for local setup, browser testing, and UI test commands.
- [`backend/app/component1/README.md`](backend/app/component1/README.md) —
  Component 1 architecture, flows, API surface, ranking formula, and guardrails;
  editable draw.io diagram at
  [`references/arch_diagram/Assura_Component1.drawio`](references/arch_diagram/Assura_Component1.drawio).
- `data/assura_prototype.sql` — reference schema and **synthetic** demo seed
  data (riders, products, policies, claims samples). Product prices and
  claim-rate figures are demo data, not verified insurer data.
- `references/` — product/domain reference material.
- `.devin/` — project planning and task checklists.

## Run the backend for manual testing

These commands use Windows PowerShell and a **local development database**.
Use a dedicated disposable database, not a database containing data you care
about. For scanned PDFs/images, install Tesseract and put it on `PATH`; text
PDFs and other endpoints can be tested without it.

### 1. Check prerequisites

Install Python 3.12, PostgreSQL 16+, and the PostgreSQL command-line client
(`psql`). From the repository root, check they are available:

```powershell
python --version
psql --version
```

### 2. Create the environment and install dependencies

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

The conditional copy preserves an existing `backend/.env`. Edit it locally;
never commit provider keys or other secrets.

### 3. Create a local PostgreSQL role and database

If you already have a dedicated local development database, skip this step and
set its connection string in `backend/.env`. Otherwise, connect using your
local PostgreSQL administrator account:

```powershell
psql -U postgres -h localhost -d postgres
```

At the `psql` prompt, create the prototype role and database (choose your own
local password if desired), then exit:

```sql
CREATE ROLE assura LOGIN PASSWORD 'assura';
CREATE DATABASE assura OWNER assura;
\q
```

If the role or database already exists, do not drop it; reuse a dedicated
development database or choose another name.

### 4. Configure the backend

Open `backend/.env` and set `ASSURA_DATABASE_URL` to match the local role and
database. The example below matches the SQL commands above:

```dotenv
ASSURA_DATABASE_URL=postgresql+psycopg://assura:assura@localhost:5432/assura
```

Set `ASSURA_OPENROUTER_API_KEY` for policy processing, text claim intake, and
readiness assessments. Set `ASSURA_SARVAM_API_KEY` as well to manually test
voice transcription/synthesis. Health checks work without provider keys. See
[`backend/.env.example`](backend/.env.example) and the environment-variable
reference in [`backend/README.md`](backend/README.md#environment-variables).

### 5. Apply migrations and load synthetic demo data

Run these commands from `backend/` with the virtual environment active:

```powershell
alembic upgrade head
psql -U assura -h localhost -d assura -v ON_ERROR_STOP=1 -f ..\data\assura_prototype.sql
```

The SQL file contains fictional demo records. The seeded rider
`10000000-0000-4000-8000-000000000001` has consent granted and a sample policy.

### 6. Start the API

From `backend/`, start the development server:

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Keep this terminal open. The interactive API explorer is at
`http://127.0.0.1:8000/docs`; logs are written to the terminal and to the
rotating file configured by `ASSURA_LOG_FILE` (default
`backend/var/logs/assura.jsonl`).

### 7. Check health and manually exercise claims

Use a second PowerShell terminal. Confirm the service and database are ready:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health/live
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

With `ASSURA_OPENROUTER_API_KEY` configured, create a text claim for the seeded
rider. Each user intent needs a unique `Idempotency-Key`; reuse the same key
only when retrying that request:

```powershell
$headers = @{
    "X-Rider-Id" = "10000000-0000-4000-8000-000000000001"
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
```

Request a readiness assessment and poll until it finishes:

```powershell
$claimId = $claim.claim_id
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

Review the report and its citations before optionally recording the package
locally in Assura:

```powershell
Invoke-RestMethod `
    -Method Post `
    -Uri "http://127.0.0.1:8000/api/v1/claims/$claimId/log" `
    -Headers $headers
```

This last action only changes the local claim status; it does not submit
anything to an insurer. For evidence uploads, voice requests, and response
details, see [`backend/app/component2/README.md`](backend/app/component2/README.md)
or use Swagger UI at `/docs`.

## Run checks

Run tests and checks from `backend/`:

```powershell
python -m pytest
ruff check app tests alembic/env.py
ruff format --check app tests alembic/env.py
mypy app
```

Unit tests run without live provider credentials or PostgreSQL. The PostgreSQL
integration test is opt-in via `ASSURA_TEST_DATABASE_URL` and requires a
disposable database; see `backend/README.md`.

For manual Component 1 testing in Postman, import
`backend/postman/Assura_Component1.postman_collection.json` and
`backend/postman/Assura_local.postman_environment.json`, then select the
**Assura Local** environment. The collection includes health, upload/status/
retry, policy, behaviour, recommendation, voice, and rider-scoping guardrail
requests with synthetic seeded IDs. Component 2 routes are documented in
Swagger UI and the Component 2 README. See the Postman section of
[`backend/README.md`](backend/README.md#testing-with-postman).

## Run the integrated frontend

Start the backend on `http://localhost:8000` as described above. Confirm
`backend/.env` allows both local Vite origins:

```dotenv
ASSURA_CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173"]
```

Then run the frontend from a second PowerShell terminal:

```powershell
cd frontend
npm ci
Copy-Item .env.example .env
npm run dev
```

Open `http://localhost:5173`. Component 1 uses the live API for policies,
behaviour, recommendations, and shared voice. Component 2 supports text and
direct voice intake, claim corrections, evidence uploads, readiness polling,
and explicit local-only logging. Claim data is not simulated when the API is
unavailable. Local logging never submits to an insurer.

Run frontend checks from `frontend/`:

```powershell
npm test -- --run
npm run typecheck
npm run build
```

## Scope and guardrails

- Prototype frontend and backend; no insurer claim submission.
- Rider-scoped access: resources outside the rider's scope return `404`.
- Policy clauses keep exact original wording plus document/page provenance, and
  all nine categories return an explicit `Not found in provided documents`
  status when absent (never "not covered").
- Synthetic catalogue/claim-rate data is explicitly labelled synthetic and
  unverified, and claim rates do not influence recommendation scores.
- No secrets are committed; use `.env` locally based on `backend/.env.example`.
