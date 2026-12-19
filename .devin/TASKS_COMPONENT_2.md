# Component 2 — Claims Intake, Matching, and Readiness

Owner: **Project owner (you)**  
Branch: **`feature/component-2-claims`**  
Scope: Backend only. Do not implement React screens or modify Component 1.

## Goal and boundaries

Help a rider describe an unforeseen incident, collect structured details and evidence, compare the incident with that rider's uploaded policies, explain missing evidence and risks, and log a claim package in Assura.

This prototype stops at local logging. It must not submit a claim to an insurer, promise approval, make a binding coverage decision, or present an AI score as a reliable actuarial probability. Any estimated claim success percentage is an illustrative preparation signal with an explicit disclaimer.

## Dependencies and shared contract

- Start from the agreed, merged backend foundation commit on `main`.
- Use shared OpenRouter, Sarvam `VoiceProvider`, PostgreSQL, storage, errors, job-status, and `PolicyContextReader` interfaces in `.devin/PLANNING.md`.
- Own only the claims module and its tests/migrations. Do not modify policy/recommendation internals.
- Target proposed routes: `POST /api/v1/claims/intake`, `GET /api/v1/claims/{claim_id}`, `POST /api/v1/claims/{claim_id}/evidence`, `POST /api/v1/claims/{claim_id}/assess`, `GET /api/v1/claims/{claim_id}/readiness`, `POST /api/v1/claims/{claim_id}/log`. The shared voice endpoints are described in the plan.
- Consume policy information through `PolicyContextReader`; do not depend on another module's private ORM models or call its internal functions.

## Task-by-task implementation

### A. Claim model and state lifecycle

- [ ] Create the claims module under the agreed backend layout with routes, request/response schemas, application logic, and repositories/adapters separated.
- [ ] Map to `voice_sessions`, `voice_turns`, `claims`, `claim_evidence`, `claim_policy_assessments`, and `claim_readiness_reports`; read rider-owned policies through the shared policy context interface.
- [ ] Support incident types: accident, hospitalization, bandh, severe weather, breakdown, and other.
- [ ] Implement legal state transitions among draft/intake/evidence-needed/ready-for-review/logged/closed; reject invalid transitions with a clear 409 response.
- [ ] Enforce rider ownership on all claim/evidence/report access. A claim ID must never let another rider read or change data.
- [ ] Make creation and evidence upload idempotent where retries could otherwise duplicate records.

### B. Voice and conversational intake

- [ ] Accept text or a Sarvam transcript as input; for audio, call the shared voice adapter with the rider's chosen language.
- [ ] Persist voice session metadata and ordered turns, but do not persist raw audio unless required and explicitly consented; use private object storage if audio retention is later enabled.
- [ ] Parse the rider's description into a strict structured claim profile: incident type, date/time, location, event description, injury/damage, parties, work/shift context, estimated earnings impact, and evidence already available.
- [ ] Use OpenRouter structured output and validate dates, enums, coordinates, and amounts in the backend. Treat unknown values as unknown, never infer missing facts.
- [ ] Return concise follow-up questions for required or decision-relevant missing details. Let the rider correct extracted details before assessment/logging.
- [ ] Handle unsupported language, STT failure, low-confidence transcript, provider timeout, and malformed model response without creating a falsely complete claim.

### C. Evidence intake

- [ ] Accept supported evidence formats with file-size/type/signature checks; allow evidence types such as photo, medical bill, FIR, platform shift log, weather record, repair receipt, and other.
- [ ] Store files privately via opaque generated storage keys; store metadata and verification state in `claim_evidence`.
- [ ] Display a checklist driven by incident type and policy requirements. Distinguish “missing,” “not provided,” and “not required/unknown.”
- [ ] Preserve upload timestamp, source filename, description, and evidence status; do not treat an uploaded file as verified evidence.
- [ ] Never include sensitive file content or transcripts in application logs.

### D. Policy matching and readiness report

- [ ] Retrieve only policies owned by the rider and their source-cited clauses, category-status records, summary, and policy period through `PolicyContextReader`.
- [ ] Shortlist policies that may relate to the incident and assess coverage, exclusions, eligibility, waiting period, limits/sub-limits, conditions, and required evidence.
- [ ] Use deterministic checks for known structured facts and OpenRouter for bounded interpretation/synthesis. Store the underlying factors and source citations for each result.
- [ ] Persist ranked `claim_policy_assessments` with fit score, rationale, factors, recommendation flag, and an explicit no-guarantee disclaimer.
- [ ] Persist a versioned `claim_readiness_reports` record with supporting factors, weakening factors, potential rejection risks, missing evidence, recommended actions, model metadata, and policy/source references.
- [ ] If a percentage is shown, label it “illustrative AI estimate—not an insurer decision or guarantee,” explain it is not actuarially validated, and avoid implying precision. Prefer a qualitative readiness band if no defensible scoring method is agreed.
- [ ] When new evidence or corrected incident details arrive, rerun assessment and create a new report version; preserve prior versions for auditability.

### E. Local claim logging

- [ ] Implement the log action as a transaction that verifies required intake fields, records `logged_at`, and moves the claim to `logged`.
- [ ] Return the claim ID, final local status, selected policy rationale, report version, and remaining caveats/evidence gaps.
- [ ] Do not call insurer, broker, Paytm, payment, or external claim-submission endpoints. Do not label local logging as insurer submission.

### F. API, tests, and acceptance

- [ ] Implement the route contracts from the shared plan with typed Pydantic inputs/outputs, consistent errors, and stable status codes.
- [ ] Add unit tests for parsing validation, state transitions, policy matching, evidence requirements, report versioning, disclaimers, and rider isolation.
- [ ] Use fake OpenRouter/Sarvam/storage/PolicyContextReader adapters for unit tests; add integration tests against a dedicated PostgreSQL test DB.
- [ ] Cover text and voice intake, STT/provider failures, missing policy, policy category not found, evidence add/retry, no matching policy, report regeneration, invalid log attempt, and successful local log.
- [ ] Verify that tests can prove no external insurer submission is made.
- [ ] Document local setup, required environment variables, route examples, migration/fixture steps, limitations, and sample responses in the PR.
- [ ] Verify `pytest`, lint, formatting, and type checks before requesting review.

## Definition of done

- A rider can create or update a claim from text or voice transcript and correct the extracted incident profile.
- The backend persists evidence metadata, matches only rider-owned policies, cites source terms, and reports missing information and risks.
- Additional evidence produces a new readiness report version without losing the previous version.
- A claim can be logged locally with a clear final status, without any insurer call or approval promise.
- Automated tests pass without live provider credentials; PostgreSQL integration tests pass on a disposable database.
- No frontend, payment flow, external insurer handoff, or sensitive-content logging is included.
