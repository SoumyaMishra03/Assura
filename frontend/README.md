# Assura frontend

The Assura frontend is a mobile-first React + TypeScript application built
around **The People's Insurance Desk** visual direction: warm paper, dark
printing ink, vermilion stamps, ticket-like policy records, clear source notes,
and editorial typography.

## Run locally

Requirements: Node.js 20+ and the Assura backend (optional for preview mode).

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Open `http://localhost:5173`.

Configure `.env`:

```dotenv
VITE_API_BASE_URL=http://localhost:8000
VITE_RIDER_ID=10000000-0000-4000-8000-000000000001
```

For API-backed use, run the FastAPI service on `VITE_API_BASE_URL` and allow
`http://localhost:5173` in its CORS origins. The API uses the prototype
`X-Rider-Id` header; this is not production authentication.

Without a reachable API the app enters **Preview mode**, showing sample policy
records clearly labelled as illustrative. API actions show errors rather than
pretending changes were saved.

## What is represented

### Connected to existing backend routes

- Health / API availability check.
- Policy register list, policy detail, category completeness, source clause
  text, document/page/extraction references, and summaries.
- Multipart policy upload, processing status polling, and retry after failure.
- Behaviour profile load/save and deterministic recommendation generation.
- Shared voice transcription for an uploaded audio note and speech synthesis
  for policy summaries.

Requests send `X-Rider-Id` and use the existing `/api/v1` routes. See
`backend/README.md` in the integrated backend branch for the canonical API
contracts and Postman collection.

### Clearly marked ClaimGuard frontend preview

ClaimGuard, Evidence, and Reports explain the documented Component 2 flow and
its expected fields, evidence types, states, report contents, and local logging
boundary. The backend branch now includes claim intake, evidence upload,
assessment, readiness, and local logging routes, but these frontend screens do
not call them yet. They are descriptive previews, not an interactive or
persistent claims workflow. They do not create claim records, make coverage
decisions, or contact an insurer.

The voice-note control calls the shared transcription route with a selected
language. Its transcript is displayed only in the browser and is not parsed or
stored as a claim.

## Build checks

```powershell
npm run typecheck
npm run build
```

\n
