# Plan: voice-language-catalog — V1

Status: completed
Spec: `spec/SPEC-voice-language-catalog.md`
Capability map: `spec/capability-map.md`

## Objective

Implement the approved shared locale catalog as an additive FastAPI route and a
typed frontend client method. Do not change existing voice routes, provider
models, page layout, or persistence.

## Implementation Order

### 1. Add the backend-owned locale registry

- Define the six confirmed locale records and per-capability flags in
  `backend/app/shared/voice/languages.py`.
- Keep provider model names and credentials out of the registry response.
- Confirm capability flags against the current Sarvam STT, Translate, and TTS
  contracts; use the current `saaras:v4` transcribe mode.

Checkpoint: registry tests assert exact locale codes, labels, ordering, and
capability flags.

### 2. Expose the additive read-only route

- Add `GET /api/v1/voice/languages` to the existing shared voice router.
- Use a typed Pydantic response and the existing rider-header convention.
- Return the catalog without calling providers or accessing the database.
- Leave `POST /voice/transcriptions` and `POST /voice/syntheses` unchanged.

Checkpoint: FastAPI route tests verify the response contract, rider scoping,
and that the existing voice routes remain registered.

### 3. Add the typed frontend client method

- Add the locale response type to `frontend/src/types.ts`.
- Add `api.voiceLanguages()` to `frontend/src/api.ts`.
- Do not add selector UI in this module; selectors belong to the two dependent
  modules and will consume the catalog.

Checkpoint: Vitest verifies the route, response parsing, and error behavior.

### 4. Run module verification

- Run backend unit/API tests and Ruff checks.
- Run frontend API tests, typecheck, and production build.
- Check OpenAPI contains the new route and existing request/response schemas
  remain unchanged.
- No live Sarvam call is part of automated tests. Before release, manually test
  `saaras:v4` with short, non-sensitive speech in each selected regional
  language.

## Dependencies and Parallelism

The registry must be defined before the route and client consume it. The route
must be typed before downstream screens integrate it. These steps are
sequential; no implementation work should modify downstream UI flows in this
module.

## Risks and Mitigations

- **STT model compatibility:** Use the documented `saaras:v4` model and require
  the manual locale smoke test before release.
- **Catalog/provider drift:** Provider capability changes may make flags stale.
  Keep the registry in one backend-owned location and test its exact contents.
- **Existing workflow regression:** Treat the route as additive and assert the
  current transcription/synthesis routes and contracts remain unchanged.
- **Unnecessary provider spend:** The catalog route performs no provider calls;
  tests use no live credentials.

## Files Expected

- `backend/app/shared/voice/languages.py`
- `backend/app/shared/voice/router.py`
- `backend/app/shared/voice/schemas.py` (if response schemas are kept separate)
- `frontend/src/types.ts`
- `frontend/src/api.ts`
- `backend/tests/unit/` catalog route tests
- `frontend/src/api.test.ts`

## Verification Commands

From the repository root in PowerShell:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/unit
.\.venv\Scripts\ruff.exe check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py
.\.venv\Scripts\ruff.exe format --check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py

Set-Location ..\frontend
npm test -- --run
npm run typecheck
npm run build
```

---

# Plan: sarvam-text-translation — V1

Status: completed
Spec: `spec/SPEC-sarvam-text-translation.md`
Capability map: `spec/capability-map.md`

## Objective

Add a shared Sarvam Translate adapter and typed application route for the two
downstream voice workflows. Keep all existing voice routes and persistence
unchanged; add only `POST /api/v1/voice/translations`.

## Implementation Order

### 1. Add translation configuration and provider seam

- Add `sarvam_translation_model` with default `sarvam-translate:v1` and document
  `ASSURA_SARVAM_TRANSLATION_MODEL` in `.env.example` and backend configuration
  docs.
- Add a small typed translation interface/result and an HTTPX Sarvam adapter.
- Use the existing Sarvam API key/base URL and injectable transport; do not add
  an SDK or a new secret.

Checkpoint: provider tests assert the exact Sarvam request mapping, header,
response parsing, and typed failure cases through `httpx.MockTransport`.

### 2. Add the bounded route and validation

- Extend shared voice request/response schemas and add
  `POST /api/v1/voice/translations`.
- Require the existing rider header.
- Validate non-empty text up to 2,000 characters and source/target codes
  against the translation-capable entries in the locale catalog.
- Return unchanged text for same-language requests without contacting Sarvam.
- Keep provider calls out of logs and map upstream failures to the existing
  safe application errors.

Checkpoint: route tests cover valid input, same-language short-circuit, invalid
locales, length limits, and the existing transcription/synthesis contracts.

### 3. Add the typed frontend client

- Add request/response types and `api.translate(...)`.
- Keep UI changes out of this module; downstream modules consume the client.

Checkpoint: Vitest verifies path, rider header, request body, parsed result, and
error behavior.

### 4. Verify the module and provider contract

- Run the focused backend and frontend tests, Ruff, typecheck, and production
  build.
- Check OpenAPI contains the additive route and existing voice schemas remain
  unchanged.
- Automated tests must not make live Sarvam calls. If an operator runs a manual
  provider smoke test, use only a short, non-sensitive phrase.

## Dependencies and Parallelism

Provider configuration and adapter must exist before route wiring. The route
contract must be established before the frontend client is verified. These
steps are sequential. The downstream behavior and policy-audio modules depend
on this translation interface and must not duplicate provider HTTP logic.

## Risks and Mitigations

- **External data transfer:** Sarvam receives each user-selected transcript or
  policy explanation segment. Do not send full source documents, do not persist
  requests, and show the user-facing disclosure in downstream screens.
- **Provider limits:** Inputs are capped at 2,000 characters. Callers split
  content into semantic segments; the provider adapter rejects oversized input
  before sending it.
- **Provider availability/quota:** Return typed errors with no response-body or
  credential leakage; do not silently fall back to a different translator.
- **Translation fidelity:** Keep source text visible and label translations as
  AI-generated; the source policy remains authoritative.
- **Cost and privacy:** No live calls from unit tests. Translation runs only
  after an explicit user action.
- **Abuse/rate limits:** This prototype has no app-level rate limiter and uses
  the existing rider-header convention. Before internet exposure, enforce
  authenticated rider identity and provider-cost limits at the deployment
  gateway.

## Files Expected

- `backend/app/shared/core/config.py`
- `backend/.env.example`
- `backend/README.md`
- `backend/app/shared/providers/translation.py`
- `backend/app/shared/providers/sarvam_translation.py`
- `backend/app/shared/voice/schemas.py`
- `backend/app/shared/voice/router.py`
- `frontend/src/types.ts`
- `frontend/src/api.ts`
- `backend/tests/unit/` translation adapter and route tests
- `frontend/src/api.test.ts`

## Verification Commands

From the repository root in PowerShell:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/unit/test_sarvam_translation.py tests/unit/test_voice_api.py
.\.venv\Scripts\ruff.exe check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py
.\.venv\Scripts\ruff.exe format --check app tests alembic/env.py alembic/versions/0004_llm_provider_defaults.py

Set-Location ..\frontend
npm test -- --run
npm run typecheck
npm run build
```

---

# Plan: cover-options-voice-fill — V1

Status: completed
Spec: `spec/SPEC-cover-options-voice-fill.md`
Capability map: `spec/capability-map.md`

## Objective

Add a microphone-assisted, review-first draft flow inside the existing Cover
options form. Reuse existing STT, the approved translation module, and
behavior-profile persistence. Add one non-persistent draft route; do not
replace or change the existing behavior GET/PUT contracts.

## Implementation Order

### 1. Provide a local-only Ollama seam

- Add a separate local structured-LLM client in the application factory,
  built from the existing Ollama configuration and never containing Groq or
  OpenAI providers.
- Expose it through an injectable dependency for policy behavior-draft code.
- Keep the existing fallback chain and its behavior unchanged for other tasks.

Checkpoint: factory/dependency tests prove the draft flow receives the
local-only client even if the general synthetic-demo fallback is enabled.

### 2. Implement strict, non-persistent draft extraction

- Add draft request/output schemas and a `BehaviorVoiceDraftService`.
- Translate the original transcript from the selected locale to `en-IN` using
  the shared `TextTranslationProvider`.
- Ask the local-only LLM for the six work-pattern fields using a strict
  structured response model.
- Treat absent, ambiguous, and out-of-range values as `null`; compute
  `missing_fields` on the server.
- Do not write a profile, transcript, or draft to the database.

Checkpoint: unit tests use fake translator and LLM interfaces and cover units,
range handling, missing fields, malformed output, and translation/provider
errors without network access.

### 3. Expose the additive rider-scoped route

- Add `POST /api/v1/riders/{rider_id}/behavior-drafts`.
- Require the existing rider header and reject path/header mismatch.
- Preserve current `GET /behavior` and `PUT /behavior` routes and schemas.

Checkpoint: API tests verify draft response, rider isolation, no database
write, safe error behavior, and existing profile persistence contract.

### 4. Add the typed frontend request

- Add the draft request/response types and `api.extractBehaviorDraft(...)`.
- Keep microphone state out of the general API client.

Checkpoint: API client tests verify the additive path, rider header, payload,
response, and error mapping.

### 5. Integrate microphone capture and review into Cover options

- Add the language selector from `api.voiceLanguages()` using only
  `speech_input` locales.
- Use browser `getUserMedia`/`MediaRecorder`, enforce the approved 30-second
  cap, stop audio tracks, and send the recording through existing transcription.
- Display the original transcript and extraction result; apply only non-null
  fields, visibly mark fields not extracted, and retain manual editing.
- Keep the existing Save profile button as the only persistence action.
- Follow existing Cover options styling and responsive layout.

Checkpoint: React tests mock microphone permission, recorder events, STT,
translation, extraction, save, cancellation, and failures. Assert there is no
save request until the rider submits the existing form.

### 6. Verify the module

- Run focused backend tests, Ruff, all frontend tests, typecheck, and build.
- Check OpenAPI shows the additive route and existing contracts remain
  unchanged.
- Do not call Sarvam or hosted LLMs from automated tests. Provider smoke tests
  are operator-run with synthetic, non-sensitive samples.

## Dependencies and Parallelism

The local-only LLM seam and draft extraction precede the API route. The
frontend client depends on that route contract; microphone UI depends on the
language catalog, translation route, and client method. Implement sequentially
to keep the reviewable draft contract stable.

## Risks and Mitigations

- **Provider availability:** Keep transcript visible after failures, preserve
  current form values, and allow retry/manual entry.
- **STT model compatibility:** The approved `saaras:v4` delta is implemented;
  require the operator locale smoke test before release.
- **Extraction uncertainty:** Null unknown/ambiguous values, enforce ranges,
  show missing fields, and require rider review.
- **Privacy:** Audio and transcript are sent to Sarvam only after the rider
  starts voice fill; extraction is Ollama-only. Persist neither audio nor
  transcript.
- **Abuse/cost:** The prototype has no app-level rate limiter and the rider
  header is not authentication. Before internet exposure, enforce authenticated
  rider identity and provider-cost limits at the deployment gateway.
- **Existing workflow regression:** Keep all profile saving behind the current
  PUT route and leave manual form editing and server validation intact.
- **Backend verification environment:** The current environment lacks
  `PIL._imaging`, `lxml.etree`, and `librt.internal`; use focused checks during
  implementation and rerun full checks after the environment is repaired.

## Files Expected

- `backend/app/shared/factory.py`
- `backend/app/shared/deps.py`
- `backend/app/component1/policies/behavior_voice.py`
- `backend/app/component1/policies/schemas.py`
- `backend/app/component1/policies/router.py`
- `backend/tests/conftest.py`
- `backend/tests/unit/test_behavior_voice.py`
- `backend/tests/unit/test_policies_api.py`
- `frontend/src/App.tsx`
- `frontend/src/App.test.tsx`
- `frontend/src/api.ts`
- `frontend/src/api.test.ts`
- `frontend/src/types.ts`
- `frontend/src/styles.css`

## Verification Commands

From the repository root in PowerShell:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/unit/test_behavior_voice.py tests/unit/test_policies_api.py tests/unit/test_voice_api.py
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\ruff.exe format --check app tests

Set-Location ..\frontend
npm test -- --run
npm run typecheck
npm run build
```

---

# Plan: saaras-v4-stt — Delta

Status: completed
Spec: `spec/SPEC-saaras-v4-stt.md`

## Implementation Order

1. Change the default and local model setting to `saaras:v4`; send explicit
   `mode=transcribe`.
2. Add sanitized upstream-status logging and provider regression tests.
3. Update the voice specs and operator smoke-test checklist.

## Risks and Mitigations

- Provider status details may contain sensitive content; log only the numeric
  status code and never the response body or audio/text.
- Keep existing transcription routes, response models, and client contracts
  unchanged.

## Verification

- Focused provider, shared-core, and voice API pytest suites pass.
- Ruff check and formatting pass; no live provider call is made in tests.

---

# Plan: claimguard-microphone-intake — Delta

Status: completed
Spec: `spec/SPEC-claimguard-microphone-intake.md`

## Implementation Order

1. Replace the audio-file selector with permission-aware browser microphone
   recording and explicit stop/cancel controls.
2. Enforce the 30-second cap and release streams/timers on stop, cancel,
   navigation, errors, and unmount.
3. Pass captured audio through the existing direct-voice and transcription
   methods; preserve text intake and transcript review.
4. Add mocked recorder tests for success, denial, cancellation, retry, and
   auto-stop.

## Risks and Mitigations

- Unsupported browsers or denied permission keep text intake available.
- Captured bytes are held only in memory and sent only after the rider chooses
  an intake action; no file picker or audio persistence is added.

## Verification

- Frontend tests cover all microphone states and confirm the file-picker
  control is absent.
- Typecheck, production build, and responsive styling checks pass.

---

# Plan: policy-audio-localization — V1

Status: completed
Spec: `spec/SPEC-policy-audio-localization.md`

## Implementation Order

1. Load listening locales from the shared catalog and add the selector to the
   existing policy detail view.
2. Build summary/highlight/disclaimer segments and per-clause simplified
   explanation requests without sending original clause text.
3. Translate non-English segments, synthesize within the existing 2,000
   character limits, and play segments sequentially.
4. Add stop/error/accessibility states and revoke generated object URLs.
5. Test English short-circuiting, regional translation order, source-text
   preservation, stopping, and URL cleanup.

## Risks and Mitigations

- Translation and TTS fail independently; surface a retryable error without
  replacing policy source text.
- Long output is segmented at sentences/sections and never sent over provider
  limits.
- No new backend endpoint, provider client, or persistence layer is added.

## Verification

- Frontend tests mock translation, synthesis, and playback; no live provider
  call is made.
- Full frontend tests, typecheck, build, Ruff, and focused backend tests pass.

---

# Plan: local-llm-demo-reliability — Delta

Status: completed
Spec: `spec/SPEC-local-llm-demo-reliability.md`

## Objective

Keep claim extraction and policy-page classification on local Ollama while
avoiding the current repeated 45-second timeouts. Preserve strict structured
validation, all existing routes, and the disabled-by-default cloud fallback.

## Implementation Order

1. Set `qwen2.5:3b` as the default Ollama model while preserving the `.env`
   override; update the local demo `.env`, `.env.example`, and setup docs.
2. Add `ollama_max_retries` with a default of zero and pass it only to the
   Ollama adapter. Leave hosted-provider retry configuration unchanged.
3. Add settings/factory/provider tests for model defaults, environment
   overrides, retry isolation, and one-attempt local timeout behavior.
4. Run synthetic, schema-constrained claim and policy prompts through the
   configured local adapter and confirm each finishes under the existing
   45-second timeout.
5. Run focused provider, claim, policy, and settings tests; Ruff, formatting,
   `git diff --check`, and the frontend regression suite.

## Dependencies and Parallelism

Configuration must precede factory wiring. Tests and documentation depend on
the final setting names. Synthetic model probes and unit tests can be run
independently after wiring; API/worker smoke checks follow those results.

## Risks and Mitigations

- **Model accuracy tradeoff:** `qwen2.5:3b` is smaller than the existing 7B
  model. Verify both response schemas with synthetic claim and policy inputs;
  keep environment override available for local comparison.
- **Timeout amplification:** Local Ollama gets no adapter-level retry; policy
  jobs retain their existing retry policy. Keep the current 45-second timeout.
- **Privacy:** Do not enable cloud fallback or log prompts, transcripts, policy
  text, or model output.
- **Environment checks:** The full backend suite has existing native Pillow /
  lxml failures; focused tests are the acceptance gate, with environment-only
  failures documented separately.

## Files Expected

- `backend/app/shared/core/config.py`
- `backend/app/shared/factory.py`
- `backend/.env`
- `backend/.env.example`
- `backend/README.md`
- `backend/tests/unit/test_shared_core.py`
- `backend/tests/unit/test_providers.py`

## Verification Commands

From the repository root in PowerShell:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/unit/test_shared_core.py tests/unit/test_providers.py tests/unit/test_voice_api.py tests/unit/test_policies_api.py
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\ruff.exe format --check app tests

Set-Location ..\frontend
npm test -- --run
npm run typecheck
npm run build
```
