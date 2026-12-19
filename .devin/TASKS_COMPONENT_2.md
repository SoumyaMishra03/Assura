# Component 2 — Claims Intake, Matching, and Readiness

Owner: **Project owner (you)**  
Branch: **`feature/component-2-claims`**  
Scope: Backend only. Do not implement React screens or modify Component 1.
Implementation status: code, API tests, documentation, and local verification are
complete. The PostgreSQL integration test is added but requires an explicitly
disposable `ASSURA_TEST_DATABASE_URL` before it can be run.

## Goal and boundaries

Help a rider describe an unforeseen incident, collect structured details and evidence, compare the incident with that rider's uploaded policies, explain missing evidence and risks, and log a claim package in Assura.

This prototype stops at local logging. It must not submit a claim to an insurer,
promise approval, make a binding coverage decision, or present a relative
policy-fit index as an approval probability. V1 readiness is qualitative; the
legacy likelihood percentage columns remain null.

## Dependencies and shared contract

- Start from the agreed, merged backend foundation commit on `main`.
- Use shared OpenRouter, Sarvam `VoiceProvider`, PostgreSQL, storage, errors, job-status, and `PolicyContextReader` interfaces in `.devin/PLANNING.md`.
- Own only the claims module and its tests/migrations. Do not modify policy/recommendation internals.
- Implemented routes: `POST /api/v1/claims/intake`, `POST /api/v1/claims/intake/voice`, `GET/PATCH /api/v1/claims/{claim_id}`, `POST /api/v1/claims/{claim_id}/evidence`, `POST /api/v1/claims/{claim_id}/assess`, `GET /api/v1/claims/{claim_id}/readiness`, and `POST /api/v1/claims/{claim_id}/log`. Intake requires `Idempotency-Key`.
- Consume policy information through `PolicyContextReader`; do not depend on another module's private ORM models or call its internal functions.

## Task-by-task implementation

### A. Claim model and state lifecycle

- [x] Create the claims module with routes, request/response schemas, application logic, and repositories/adapters separated.
- [x] Map claim and shared voice tables; read rider-owned policies through the shared policy context interface.
- [x] Support incident types: accident, hospitalization, bandh, severe weather, breakdown, and other.
- [x] Implement legal state transitions among draft/intake/evidence-needed/ready-for-review/logged/closed; reject invalid transitions with a clear 409 response.
- [x] Enforce rider ownership on all claim/evidence/report access. A claim ID must never let another rider read or change data.
- [x] Make creation and evidence upload idempotent where retries could otherwise duplicate records.

### B. Voice and conversational intake

- [x] Accept text or a Sarvam transcript as input; for audio, call the shared voice adapter with the rider's chosen language.
- [x] Persist voice session metadata and ordered turns, but do not persist raw audio.
- [x] Parse the rider's description into a strict structured claim profile: incident type, date/time, location, event description, injury/damage, parties, work/shift context, estimated earnings impact, and evidence already available.
- [x] Use OpenRouter structured output and validate dates, enums, coordinates, and amounts in the backend. Treat unknown values as unknown, never infer missing facts.
- [x] Return concise follow-up questions for required or decision-relevant missing details. Let the rider correct extracted details before assessment/logging.
- [x] Handle unsupported language, STT failure, configurable low-confidence transcripts, provider timeout, and malformed model response without creating a falsely complete claim.

### C. Evidence intake

- [x] Accept supported evidence formats with file-size/type/signature checks; allow photo, medical bill, FIR, platform shift log, weather record, repair receipt, and other.
- [x] Store files privately via opaque generated storage keys; store metadata and verification state in `claim_evidence`.
- [x] Display a checklist driven by incident type and policy requirements. Distinguish missing, not provided, and unknown.
- [x] Preserve upload timestamp, sanitized source filename, description, and evidence status; do not treat an uploaded file as verified evidence.
- [x] Never include sensitive file content or transcripts in application logs.

### D. Policy matching and readiness report

- [x] Retrieve only policies owned by the rider and their source-cited clauses, category-status records, and policy period through `PolicyContextReader`.
- [x] Assess every rider-owned policy with bounded interpretation and deterministic status/date checks; unknown policy terms remain unknown.
- [x] Use deterministic checks for known structured facts and OpenRouter for bounded interpretation/synthesis. Store the underlying factors and source citations for each result.
- [x] Persist ranked `claim_policy_assessments` with a relative fit index, rationale, factors, recommendation flag, and an explicit no-guarantee disclaimer.
- [x] Persist a versioned `claim_readiness_reports` record with supporting factors, weakening factors, potential rejection risks, missing evidence, recommended actions, model metadata, and policy/source references.
- [x] Keep readiness qualitative and likelihood percentages null.
- [x] When new evidence, corrected incident details, or policy context changes, rerun assessment and create a new report version; preserve prior versions for auditability.

### E. Local claim logging

- [x] Implement the log action as a transaction that verifies required intake fields, records `logged_at`, and moves the claim to `logged`.
- [x] Return the claim ID, final local status, selected policy rationale, report version, and remaining caveats/evidence gaps.
- [x] Do not call insurer, broker, Paytm, payment, or external claim-submission endpoints. Do not label local logging as insurer submission.

### F. API, tests, and acceptance

- [x] Implement the route contracts from the shared plan with typed Pydantic inputs/outputs, consistent errors, and stable status codes.
- [x] Add unit tests for parsing validation, state transitions, policy matching, evidence requirements, report versioning, disclaimers, and rider isolation.
- [x] Use fake OpenRouter/Sarvam/storage/PolicyContextReader adapters for unit tests; extend the disposable PostgreSQL integration test to cover claims.
- [x] Cover text and voice intake, STT/provider failures, missing policy, policy category not found, evidence add/retry, no matching policy, report regeneration, invalid log attempt, and successful local log.
- [x] Verify that tests can prove no external insurer submission is made.
- [x] Document local setup, required environment variables, route examples, migration/fixture steps, and limitations.
- [x] Verify the unit/API suite, lint, formatting, and type checks.

## Definition of done

- A rider can create or update a claim from text or voice transcript and correct the extracted incident profile.
- The backend persists evidence metadata, matches only rider-owned policies, cites source terms, and reports missing information and risks.
- Additional evidence produces a new readiness report version without losing the previous version.
- A claim can be logged locally with a clear final status, without any insurer call or approval promise.
- Automated unit/API tests pass without live provider credentials. PostgreSQL integration coverage is ready but must be run against a disposable database before declaring the full database acceptance complete.
- No frontend, payment flow, external insurer handoff, or sensitive-content logging is included.
