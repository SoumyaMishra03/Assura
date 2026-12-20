# Assura frontend

The mobile-first React + TypeScript application follows **The People's
Insurance Desk** visual direction: warm paper, dark printing ink, vermilion
stamps, ticket-like policy records, clear source notes, and editorial
typography.

## Run locally

Requirements: Node.js 20+ and the Assura backend. Start the backend on port
`8000` first; setup and database instructions are in
[`../backend/README.md`](../backend/README.md).

```powershell
cd frontend
npm ci
Copy-Item .env.example .env
npm run dev
```

Open `http://localhost:5173`.

Configure `.env`:

```dotenv
VITE_API_BASE_URL=http://localhost:8000
VITE_RIDER_ID=10000000-0000-4000-8000-000000000001
```

In `backend/.env`, allow the local Vite origins. The committed backend example
already includes these values:

```dotenv
ASSURA_CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173","http://localhost:5174","http://127.0.0.1:5174"]
```

Restart the backend after changing CORS settings. CORS is restricted to the
configured origins and permits the `Idempotency-Key` header needed by claim
intake. Requests use `X-Rider-Id`, which is a prototype scope header, not
production authentication.

If the API is unavailable, policy screens may show clearly labelled synthetic
sample records. Claim actions are never simulated or shown as saved when a
write fails.

## Connected workflows

### Component 1: Policy Desk

- Health/readiness checks, rider-scoped policy list, policy detail, category
  completeness, source clauses, document/page provenance, and summaries.
- Multipart policy upload, processing status polling, and retry after failure.
- Behaviour profile load/save and recommendation generation.
- Shared voice transcription and speech synthesis for policy summaries.

### Component 2: ClaimGuard

- Text incident intake and direct audio intake through
  `/api/v1/claims/intake/voice`.
- Persisted claim ID/status, extracted profile, missing details, follow-up
  questions, and corrections restricted to supported backend fields.
- Evidence upload for PDF, DOCX, JPG/JPEG, PNG, JSON, and TXT, with verification
  metadata and the server-driven checklist.
- Queued assessment polling and a versioned report with supporting/weakening
  factors, risks, suggested actions, policy fit rationale, and page citations.
- Explicit confirmation before local logging in Assura.

Claim descriptions, transcripts, and the active claim are held in page memory
only; they are not placed in URLs or browser local storage. The active workflow
is retained while navigating within the app, but a full page refresh does not
restore the selected claim because the backend does not expose a claim-list
route.

Direct voice intake sends audio to the claim endpoint for transcription and
profile extraction. A separate **Transcribe only** action uses the shared
voice-transcription route; its transcript is displayed in the browser and is
not saved as a claim. Voice intake requires a Sarvam key. Text intake and
readiness assessment use Ollama locally. Optional Groq then OpenAI fallback
must be explicitly enabled on the backend and used only with synthetic demo
data; OpenAI may incur charges. Consent, provider, quota, network, and
validation errors are shown without claiming the write succeeded.

Readiness is an AI-assisted preparation report, not coverage adjudication,
legal advice, or a guarantee. Policy fit scores are relative fit indices, not
approval likelihoods. Evidence uploads begin unverified. “Unknown” does not
mean “not covered.” Local logging creates an Assura record only; it never
submits to an insurer, broker, or payment provider.

The API contracts and Postman collection are documented in
[`../backend/README.md`](../backend/README.md).

## Tests and build

Run the frontend checks from `frontend/`:

```powershell
npm test -- --run
npm run test:watch
npm run typecheck
npm run build
```

Vitest/jsdom and React Testing Library cover the API client, representative
policy and recommendation screens, claim text/voice intake, evidence,
readiness polling, error states, and local-only logging. The tests mock
`fetch`; live provider credentials are not needed.
