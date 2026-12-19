# Assura

Assura is a prototype assistant for delivery riders to understand their
insurance policies and compare cover options. This repository currently
contains the **backend** implementation of **Component 1** (policy document
ingestion and understanding, plain-language explanations, and behaviour-aware
policy recommendations), plus the shared foundation for later components.

## Repository contents

- `backend/` — FastAPI backend (Python 3.12, PostgreSQL, SQLAlchemy, Alembic).
  Source is organised into `app/component1/` (policy understanding and
  recommendations) and `app/shared/` (API/core/db/jobs/providers/storage/voice
  foundation), plus `alembic/`, `tests/`, and an importable `postman/`
  collection/environment. Component 2 claims code is intentionally not included
  on this branch; its folder is left empty for that separate work. See
  [`backend/README.md`](backend/README.md) for setup, environment variables,
  migrations, route examples, processing details, Postman steps, and tests.
- [`backend/app/component1/README.md`](backend/app/component1/README.md) —
  Component 1 architecture, flows, API surface, ranking formula, and guardrails;
  editable draw.io diagram at
  [`references/arch_diagram/Assura_Component1.drawio`](references/arch_diagram/Assura_Component1.drawio).
- `data/assura_prototype.sql` — reference schema and **synthetic** demo seed
  data (riders, products, policies, claims samples). Product prices and
  claim-rate figures are demo data, not verified insurer data.
- `references/` — product/domain reference material.
- `.devin/` — project planning and task checklists.

## Quick start

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env   # configure ASSURA_DATABASE_URL and provider keys as needed
alembic upgrade head
psql -U assura -h localhost -d assura -v ON_ERROR_STOP=1 -f ..\data\assura_prototype.sql
uvicorn app.main:app --reload --port 8000
```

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

To test the API manually in Postman, import
`backend/postman/Assura_Component1.postman_collection.json` and
`backend/postman/Assura_local.postman_environment.json`, then select the
**Assura Local** environment. The collection includes health, upload/status/
retry, policy, behaviour, recommendation, voice, and rider-scoping guardrail
requests with synthetic seeded IDs; see the Postman section of
[`backend/README.md`](backend/README.md#testing-with-postman).

## Scope and guardrails

- Backend only; no frontend or insurer claim submission.
- Rider-scoped access: resources outside the rider's scope return `404`.
- Policy clauses keep exact original wording plus document/page provenance, and
  all nine categories return an explicit `Not found in provided documents`
  status when absent (never "not covered").
- Synthetic catalogue/claim-rate data is explicitly labelled synthetic and
  unverified, and claim rates do not influence recommendation scores.
- No secrets are committed; use `.env` locally based on `backend/.env.example`.
