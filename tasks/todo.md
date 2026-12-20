# Tasks: voice-language-catalog — V1

Plan: `tasks/plan.md`
Spec: `spec/SPEC-voice-language-catalog.md`

- [x] Task: Add the backend-owned locale registry and response model.
  - Acceptance: The six approved locales (`en-IN`, `hi-IN`, `bn-IN`, `kn-IN`,
    `ta-IN`, `te-IN`) have stable labels and capability flags; provider model
    names and credentials are not exposed.
  - Verify: Unit tests assert the exact records and response-model validation.
  - Files: `backend/app/shared/voice/languages.py`,
    `backend/app/shared/voice/schemas.py`,
    `backend/tests/unit/test_voice_languages.py`.

- [x] Task: Expose the read-only locale catalog from the shared voice router.
  - Acceptance: `GET /api/v1/voice/languages` returns the typed catalog and
    follows the existing rider-header convention; transcription and synthesis
    route contracts remain unchanged.
  - Verify: Voice API tests cover the response, rider header, and existing
    voice-route regression cases.
  - Files: `backend/app/shared/voice/router.py`,
    `backend/tests/unit/test_voice_api.py`.

- [x] Task: Add the typed frontend catalog client.
  - Acceptance: `api.voiceLanguages()` returns the catalog using the existing
    API error handling; locale data is not duplicated in selectors.
  - Verify: Vitest checks request path and parsed response; run typecheck.
  - Files: `frontend/src/types.ts`, `frontend/src/api.ts`,
    `frontend/src/api.test.ts`.

- [x] Task: Verify the automated locale-catalog checks.
  - Acceptance: Backend and frontend checks pass, OpenAPI includes the
    additive route, and no existing voice route or database schema changes.
  - Verify:
    `.\.venv\Scripts\python.exe -m pytest tests/unit/test_voice_languages.py tests/unit/test_voice_api.py`
    `.\.venv\Scripts\ruff.exe check app tests`
    `npm test -- --run`
    `npm run typecheck`
    `npm run build`.
  - Files: No additional files; fix only failures in the owned files above.

- [ ] Task: Manually verify STT locale availability before release.
  - Acceptance: `saaras:v4` accepts short, non-sensitive speech in Hindi,
    Bengali, Kannada, Tamil, and Telugu.
  - Verify: Operator performs the smoke test with a provider-approved,
    non-sensitive sample; do not use real rider or policy information.
  - Files: None.

---

# Tasks: sarvam-text-translation — V1

Plan: `tasks/plan.md`
Spec: `spec/SPEC-sarvam-text-translation.md`

- [x] Task: Add the translation model setting and setup documentation.
  - Acceptance: `sarvam_translation_model` defaults to
    `sarvam-translate:v1`; `.env.example` and backend docs describe the
    non-secret setting without changing the API key configuration.
  - Verify: Settings tests verify the default and environment override; check
    `.env.example` contains no credentials.
  - Files: `backend/app/shared/core/config.py`, `backend/.env.example`,
    `backend/README.md`.

- [x] Task: Implement the injectable Sarvam translation adapter.
  - Acceptance: The adapter sends the configured model, `input`, and source /
    target codes with `api-subscription-key`; it parses `translated_text`,
    short-circuits same-language requests, and returns typed safe errors.
  - Verify: Mock-transport tests cover success, same-language no-call,
    malformed responses, timeout, rejected request, 429, and 5xx. Logs do not
    contain input/output text or credentials.
  - Files: `backend/app/shared/providers/translation.py`,
    `backend/app/shared/providers/sarvam_translation.py`,
    `backend/tests/unit/test_sarvam_translation.py`.

- [x] Task: Add the bounded translation route.
  - Acceptance: `POST /api/v1/voice/translations` requires rider scope,
    validates catalog locales and the 2,000-character limit, returns typed
    translation output, and leaves existing voice routes unchanged.
  - Verify: Voice API tests cover valid input, unsupported locales,
    overlength text, rider-header requirements, same-language behavior, and
    OpenAPI registration.
  - Files: `backend/app/shared/voice/schemas.py`,
    `backend/app/shared/voice/router.py`,
    `backend/tests/unit/test_voice_api.py`.

- [x] Task: Add the typed frontend translation client.
  - Acceptance: `api.translate(...)` uses the additive route and existing error
    handling; no UI work is introduced in this module.
  - Verify: Vitest checks request path, rider header, body, response, and
    structured errors; typecheck passes.
  - Files: `frontend/src/types.ts`, `frontend/src/api.ts`,
    `frontend/src/api.test.ts`.

- [x] Task: Verify automated translation-module checks.
  - Acceptance: Focused backend/frontend checks pass, OpenAPI includes the
    additive translation route, and no database migration or live provider
    call is needed.
  - Verify: Focused backend tests, Ruff, all frontend tests, typecheck, build,
    OpenAPI registration, and `git diff --check` pass. The complete backend
    suite and mypy remain blocked by missing native modules in this environment
    (`PIL._imaging`, `lxml.etree`, and `librt.internal`).
  - Files: No additional files; fix only failures in the owned files above.

- [ ] Task: Manually verify Sarvam translation before release.
  - Acceptance: `sarvam-translate:v1` successfully translates a short
    non-sensitive phrase for the selected regional locales. If the provider
    rejects the model or account, report the sanitized status and do not
    change provider configuration without approval.
  - Verify: Operator performs the provider smoke test; do not use real rider
    or policy information.
  - Files: None.

---

# Tasks: cover-options-voice-fill — V1

Plan: `tasks/plan.md`
Spec: `spec/SPEC-cover-options-voice-fill.md`

- [x] Task: Add the local-only Ollama client seam.
  - Acceptance: The application exposes an injectable Ollama-only structured
    client for voice behavior extraction; it contains no Groq/OpenAI fallback,
    even when the general synthetic-demo fallback is enabled.
  - Verify: Factory/dependency tests assert the draft dependency uses the
    local-only client; existing general LLM routing behavior is unchanged.
  - Files: `backend/app/shared/factory.py`, `backend/app/shared/deps.py`,
    `backend/tests/conftest.py`, `backend/tests/unit/test_shared_core.py`.

- [x] Task: Implement typed behavior draft extraction.
  - Acceptance: The service translates the transcript to `en-IN`, extracts
    only the six approved fields, returns null for absent/ambiguous/out-of-range
    values, and computes `missing_fields`; it performs no persistence.
  - Verify: Unit tests use fake translator/local LLM interfaces and cover
    locale mapping, field ranges, unknowns, malformed output, and provider
    errors.
  - Files: `backend/app/component1/policies/behavior_voice.py`,
    `backend/app/component1/policies/schemas.py`,
    `backend/tests/unit/test_behavior_voice.py`.

- [x] Task: Add the rider-scoped draft endpoint.
  - Acceptance: `POST /api/v1/riders/{rider_id}/behavior-drafts` validates
    rider scope and returns an ephemeral draft; existing behavior GET/PUT
    routes and schemas remain unchanged.
  - Verify: API tests cover valid drafts, rider mismatch, no profile write,
    validation/provider errors, and OpenAPI registration.
  - Files: `backend/app/component1/policies/router.py`,
    `backend/tests/unit/test_policies_api.py`.

- [x] Task: Add the typed frontend draft client.
  - Acceptance: `api.extractBehaviorDraft(...)` uses the additive endpoint and
    existing error handling without changing `api.saveBehavior(...)`.
  - Verify: Vitest checks rider scope, request payload, response, and errors.
  - Files: `frontend/src/types.ts`, `frontend/src/api.ts`,
    `frontend/src/api.test.ts`.

- [x] Task: Integrate microphone capture and review into Cover options.
  - Acceptance: The existing form offers catalog-backed language selection,
    captures up to 30 seconds, shows transcript and draft, leaves null fields
    unchanged, and requires the existing Save profile submission to persist.
  - Verify: React tests mock browser permission/MediaRecorder and provider
    responses; assert failure/cancel/manual-edit states and no implicit save.
  - Files: `frontend/src/App.tsx`, `frontend/src/styles.css`,
    `frontend/src/App.test.tsx`.

- [x] Task: Verify automated voice-fill checks.
  - Acceptance: Focused backend/frontend tests, Ruff, typecheck, and build pass;
    no database migration, live Sarvam call, or hosted LLM call is required.
  - Verify: Focused backend tests, all frontend tests, typecheck, build, Ruff,
    OpenAPI route registration, and `git diff --check` pass. The full backend
    suite still fails on the environment's missing Pillow/lxml native modules.
  - Files: No additional files; fix only failures in the owned files above.

- [ ] Task: Operator-run voice-fill provider smoke test before release.
  - Acceptance: `saaras:v4` transcribes short, synthetic, non-sensitive speech
    in each selected regional language and Sarvam Translate normalizes the transcript.
  - Verify: Operator performs the external provider calls without using real
    rider or policy information.
  - Files: None.

---

# Tasks: saaras-v4-stt — Delta

Plan: `tasks/plan.md`
Spec: `spec/SPEC-saaras-v4-stt.md`

- [x] Task: Update the STT model and explicit transcription mode.
  - Acceptance: Default, local `.env`, `.env.example`, and docs use
    `saaras:v4`; Sarvam receives `mode=transcribe` and the selected locale.
  - Verify: Mock transport asserts multipart fields and settings default.
  - Files: `backend/app/shared/core/config.py`,
    `backend/app/shared/providers/sarvam.py`, `backend/.env`,
    `backend/.env.example`, `backend/README.md`,
    `backend/tests/unit/test_providers.py`,
    `backend/tests/unit/test_shared_core.py`.

- [x] Task: Add sanitized transcription rejection diagnostics.
  - Acceptance: Provider logs include only the upstream status code, never
    provider response content, credentials, transcript, or audio.
  - Verify: Mocked 400 response asserts status logging and response-body
    redaction.
  - Files: `backend/app/shared/providers/sarvam.py`,
    `backend/tests/unit/test_providers.py`.

- [x] Task: Verify the STT delta.
  - Acceptance: Focused provider/voice tests, Ruff, and formatting pass without
    live Sarvam calls.
  - Verify: Backend focused pytest, Ruff check/format, and `git diff --check`.
  - Files: No additional files.

---

# Tasks: claimguard-microphone-intake — Delta

Plan: `tasks/plan.md`
Spec: `spec/SPEC-claimguard-microphone-intake.md`

- [x] Task: Replace the audio-file picker with live microphone recording.
  - Acceptance: ClaimGuard captures microphone audio with start, stop, cancel,
    permission feedback, elapsed time, a 30-second cap, and cleanup on
    navigation/unmount; text intake remains intact.
  - Verify: Mocked `MediaRecorder` tests cover stop, cancel, permission denial,
    auto-stop, and file-picker absence.
  - Files: `frontend/src/claims/ClaimWorkflow.tsx`,
    `frontend/src/styles.css`, `frontend/src/App.test.tsx`.

- [x] Task: Preserve the existing claim/transcription choices.
  - Acceptance: A captured recording can create a claim through the existing
    route or be transcribed for review and transfer to text intake.
  - Verify: Tests assert the existing API methods receive the captured `File`,
    selected language, and stable retry idempotency key.
  - Files: `frontend/src/claims/ClaimWorkflow.tsx`,
    `frontend/src/App.test.tsx`.

---

# Tasks: policy-audio-localization — V1

Plan: `tasks/plan.md`
Spec: `spec/SPEC-policy-audio-localization.md`

- [x] Task: Add catalog-driven listening language selection.
  - Acceptance: My policies uses only catalog-supported output/translation
    locales, defaults to English, and keeps source wording visible.
  - Verify: Frontend workflow tests load catalog choices and preserve policy
    source text.
  - Files: `frontend/src/App.tsx`, `frontend/src/styles.css`,
    `frontend/src/App.test.tsx`.

- [x] Task: Translate and synthesize selected policy explanations.
  - Acceptance: English skips translation; regional audio translates summary,
    highlights, disclaimers, or an individual simplified explanation before
    existing TTS; original clause text is never sent.
  - Verify: Mocked frontend tests assert provider order and text selection.
  - Files: `frontend/src/App.tsx`, `frontend/src/App.test.tsx`.

- [x] Task: Queue playback and clean up audio resources.
  - Acceptance: Content respects the 2,000-character route limits, plays
    sequentially, supports stop/retry, and revokes object URLs.
  - Verify: Tests assert sequential playback, stop, and URL revocation.
  - Files: `frontend/src/App.tsx`, `frontend/src/styles.css`,
    `frontend/src/App.test.tsx`.

- [x] Task: Run final automated verification.
  - Acceptance: Frontend tests, typecheck/build, focused backend tests, Ruff,
    format check, and diff check pass. Full-suite environment blockers are
    recorded separately.
  - Verify: Commands and outcomes are summarized in the implementation report.
  - Files: No additional files.

---

# Tasks: local-llm-demo-reliability — Delta

Plan: `tasks/plan.md`
Spec: `spec/SPEC-local-llm-demo-reliability.md`

- [x] Task: Update the local model defaults and setup documentation.
  - Acceptance: `qwen2.5:3b` is the settings default and documented local
    default; `.env.example` uses the 3B model and `ASSURA_OLLAMA_MAX_RETRIES=0`;
    the local `.env` is updated without touching credentials. The 45-second
    timeout and cloud-fallback default remain unchanged.
  - Verify: Settings tests cover defaults and environment overrides; inspect
    only the named non-secret environment keys.
  - Files: `backend/app/shared/core/config.py`, `backend/.env`,
    `backend/.env.example`, `backend/README.md`.

- [x] Task: Apply the Ollama-specific retry budget in provider construction.
  - Acceptance: The local Ollama adapter gets zero retries by default; hosted
    providers retain `llm_max_retries` and cloud fallback remains disabled.
  - Verify: Factory tests inspect each provider's retry configuration.
  - Files: `backend/app/shared/factory.py`,
    `backend/tests/unit/test_shared_core.py`.

- [x] Task: Add regression coverage for a single local timeout attempt.
  - Acceptance: An Ollama timeout with zero retries makes one request and
    returns the existing safe timeout error; hosted retry behavior is
    unchanged.
  - Verify: Mock-transport tests count requests and assert no prompt or model
    response is logged.
  - Files: `backend/tests/unit/test_providers.py`.

- [x] Task: Verify both structured tasks on local Ollama.
  - Acceptance: Synthetic Hindi claim extraction and synthetic policy-page
    classification return their existing Pydantic models within 45 seconds
    through the configured local model.
  - Verify: Use the app's configured Ollama client with synthetic-only
    payloads; no Sarvam, cloud LLM, or database writes.
  - Files: No additional files.

- [x] Task: Run focused and regression checks.
  - Acceptance: Relevant backend tests, Ruff, format check, frontend tests,
    typecheck, build, and `git diff --check` pass. Existing full-backend native
    dependency blockers are documented.
  - Verify:
    `.\.venv\Scripts\python.exe -m pytest tests/unit/test_shared_core.py tests/unit/test_providers.py tests/unit/test_voice_api.py tests/unit/test_policies_api.py`
    `.\.venv\Scripts\ruff.exe check app tests`
    `.\.venv\Scripts\ruff.exe format --check app tests`
    `npm test -- --run`
    `npm run typecheck`
    `npm run build`
  - Files: No additional files.
