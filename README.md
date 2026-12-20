# Assura

Assura helps delivery riders understand the insurance they already have and
prepare an organized record after an incident. It brings together a policy
desk and a claim-preparation workflow in one local prototype.

This guide gets the prototype running on your computer. You do not need to be a
developer to follow it; copy the commands into the indicated PowerShell
windows.

## What you can try

- **Policy Desk (Component 1):** review policies, source clauses, and missing
  information; upload policy documents; update a behaviour profile; and view
  recommendations.
- **ClaimGuard (Component 2):** describe an incident by text or voice, review
  extracted details, upload evidence, check a cited readiness report, and
  optionally log the package inside Assura.

Assura prepares information; it does not decide coverage or send a claim to an
insurer. The seeded policies, riders, product prices, and claim-rate figures
are synthetic demo data, not verified insurer information.

## Before your first run

1. **Set up the backend and its local database.** Follow
   [Backend setup](backend/README.md#set-up-and-run-the-backend). That guide
   covers Python, PostgreSQL, migrations, demo data, provider keys, and safe
   database setup.
2. **Install Node.js 20 or newer.**
3. **Install frontend packages and create its local settings.** Open a
   PowerShell terminal at the repository folder and run:

   ```powershell
   Set-Location frontend
   npm ci
   if (-not (Test-Path .env)) { Copy-Item .env.example .env }
   ```

   The example frontend settings point to the local API and the seeded demo
   rider. Keep local `.env` files private; never put API keys in the frontend
   settings.
4. **Check backend browser settings.** In `backend/.env`, make sure
   `ASSURA_CORS_ORIGINS` includes both local frontend addresses:

   ```dotenv
   ASSURA_CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173","http://localhost:5174","http://127.0.0.1:5174"]
   ```

   The backend example already includes these. Restart the backend after
   changing this setting.

## Start the prototype

Open two PowerShell terminals at the repository folder. Keep both open while
you use Assura.

### Terminal 1: start the backend

```powershell
Set-Location backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API should report that it is running. You can check it in a browser at
`http://127.0.0.1:8000/health/ready`; the interactive API reference is at
`http://127.0.0.1:8000/docs`.

### Terminal 2: start the frontend

```powershell
Set-Location frontend
npm run dev
```

Open **http://localhost:5173** in your browser. If the page says the API is
unavailable, make sure Terminal 1 is still running, then check the backend
health link and the CORS setting above.

## Try a complete walkthrough

Use the seeded rider already selected in the frontend:
`10000000-0000-4000-8000-000000000001`.

1. **Check the policy desk.** Select **My policies** to view the synthetic
   sample policy and its source details. You can upload a policy you have
   permission to share; processing uses the local Ollama model configured in
   `backend/.env`.
2. **Review coverage options.** Open **Cover options** to see the seeded
   behaviour profile and recommendations. Update the profile with information
   the rider has provided; do not guess their work pattern.
3. **Start ClaimGuard.** Choose **ClaimGuard**, then describe an incident in
   text or select an audio file for direct voice intake. Text intake and
   readiness assessment use Ollama locally. Optional cloud fallback uses Groq
   then OpenAI, only when explicitly enabled for synthetic demo data; OpenAI
   usage may incur charges. Voice intake requires a Sarvam key.
4. **Review before continuing.** Check the extracted profile and correct it if
   needed. Add relevant evidence and review the server-provided checklist.
5. **Assess readiness.** Request an assessment and wait for the report. Review
   its source citations, missing items, and risks. A readiness report is
   preparation assistance, not approval or a guarantee.
6. **Optionally log locally.** Confirm the local logging action if you want to
   record the prepared package in Assura. Nothing is sent to an insurer.

If Ollama is not installed/configured, you can still check that the app opens,
the API connects, and the seeded policy data loads. Provider-backed processing
will return a clear configuration error instead of pretending it succeeded.

## If you get stuck

- **API unavailable:** start the backend and check
  `http://127.0.0.1:8000/health/ready`.
- **Browser reports a connection or CORS error:** use a frontend address at
  `localhost:5173` or `localhost:5174`; confirm the matching local origins are
  configured in the backend, then restart it.
- **Policy or claim processing fails:** confirm Ollama is running and
  `ASSURA_OLLAMA_MODEL` names an installed model. Cloud fallback is off by
  default; enable it only for synthetic local-demo data and configure the
  Groq/OpenAI keys in `backend/.env`. Keep the worker enabled with
  `ASSURA_JOBS_ENABLED=true`.
- **Database migration reports existing tables:** stop and use a fresh,
  dedicated development database. Do not drop a database containing data you
  care about or mark migrations complete blindly.
- **Want the exact API steps?** Open Swagger at
  `http://127.0.0.1:8000/docs` or follow the backend's
  [manual claim smoke test](backend/README.md#manual-claim-smoke-test).

Stop either server by pressing **Ctrl+C** in its terminal.

## More information

- [Backend setup, API routes, configuration, manual tests, and guardrails](backend/README.md)
- [Frontend setup, connected workflows, and UI test commands](frontend/README.md)
- [Component 1 architecture and policy flow](backend/app/component1/README.md)
- [Component 2 claim API details](backend/app/component2/README.md)

## Run checks after making changes

From `frontend/`:

```powershell
npm test -- --run
npm run typecheck
npm run build
```

From `backend/`:

```powershell
python -m pytest
ruff check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py
ruff format --check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py
mypy app
```
