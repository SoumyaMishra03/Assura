# Spec: cover-options-voice-fill — V1

Status: implemented
Capability map: `spec/capability-map.md`
Dependencies: `voice-language-catalog`, `sarvam-text-translation`

## Objective

Let a delivery rider populate the existing Cover options work-pattern form by
speaking naturally in English or one of the five selected regional languages.
The existing form remains the source of truth: voice input creates a draft,
shows the transcript and extracted values, and never saves automatically.

The rider can correct any value and use the existing **Save profile** action.
The existing server-side behavior-profile validation remains authoritative.

## Assumptions

1. Voice input is added inline to the existing Cover options form; there is no
   new page or replacement form.
2. The browser captures audio through `MediaRecorder` and sends it to the
   existing `/voice/transcriptions` route, configured for `saaras:v4` in
   transcribe mode.
3. The original transcript is translated to `en-IN` by the shared
   `sarvam-text-translation` module before a local Ollama model extracts the
   fields. The LLM extraction step does not use Groq/OpenAI fallback.
4. The UI displays the original transcript and the draft. Null/unknown values
   leave current form values unchanged and are visibly marked as not extracted.
5. The form profile source becomes `rider_reported` only when at least one
   extracted field is applied.
6. V1 recording is capped at 30 seconds to match the existing interactive
   Sarvam STT route; longer recordings would need a separately scoped batch
   workflow.

## Tech Stack

- Frontend: React 18, TypeScript 5, Vite 6, browser `MediaRecorder` and
  `getUserMedia`; no new runtime dependency.
- Backend: Python 3.12+, FastAPI, Pydantic v2, existing structured LLM
  adapter, Sarvam STT and the shared Sarvam Translate adapter.
- Storage: no database migration or new persistence.

## Commands

From the repository root in PowerShell:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/unit/test_behavior_voice.py tests/unit/test_voice_api.py
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\ruff.exe format --check app tests

Set-Location ..\frontend
npm test -- --run
npm run typecheck
npm run build
```

Development commands remain:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

Set-Location frontend
npm run dev
```

## Project Structure

- `frontend/src/App.tsx`: inline voice controls and draft review in the existing
  Cover options form.
- `frontend/src/api.ts` and `frontend/src/types.ts`: typed draft extraction
  request/response.
- `backend/app/component1/policies/router.py`: additive rider-scoped draft
  route.
- `backend/app/component1/policies/behavior_voice.py`: transcript
  normalization, local structured extraction, and null-field handling.
- `backend/app/component1/policies/schemas.py`: strict draft request/output
  models; no changes to the saved behavior schema.
- `backend/tests/unit/test_behavior_voice.py` and
  `backend/tests/unit/test_policies_api.py`: extraction and route behavior.
- `frontend/src/`: mocked microphone, transcript, draft-review, and
  save-separation tests.

## Interface

### Existing Routes Reused Unchanged

- `POST /api/v1/voice/transcriptions` accepts the recorded file and selected
  `language` and returns a transcript.
- `POST /api/v1/voice/translations` normalizes the transcript from the selected
  language to `en-IN`.
- `PUT /api/v1/riders/{rider_id}/behavior` remains the only persistence
  operation for the behavior profile.

### Additive Draft Route

`POST /api/v1/riders/{rider_id}/behavior-drafts` requires the existing
`X-Rider-Id` header and rejects a path/header rider mismatch. It accepts the
transcript already returned by the existing STT route:

```json
{
  "transcript": "I work about eight hours a day...",
  "language_code": "hi-IN"
}
```

The transcript is non-empty and limited to 2,000 characters. The response is
an ephemeral draft, not a stored record:

```json
{
  "observation_days": 30,
  "average_shift_hours": 8,
  "night_shift_pct": null,
  "rainy_shift_pct": 20,
  "high_risk_area_shift_pct": null,
  "monthly_bandh_exposure": 2,
  "missing_fields": ["night_shift_pct", "high_risk_area_shift_pct"]
}
```

Each extracted field is optional and must satisfy the existing behavior bounds:
observation window `0..3650` days, shift hours `0..24` per day, shift
percentages `0..100`, and bandh exposure `0..31` days per month. The extractor
must return `null` for facts that are absent, ambiguous, or outside those
bounds; it must not clamp or infer a value. `missing_fields` is computed from
the null fields by the backend.

The route returns HTTP 200 on successful extraction and the existing typed
error envelope for invalid input or provider failures. It does not write to the
database, update recommendations, or log transcript/model text.

## Code Style

Keep the current typed state-update and explicit persistence pattern:

```typescript
const updateBehavior = (field: keyof BehaviorProfile, value: string) => {
  setBehavior((current) => ({
    ...current,
    [field]: field === "profile_source" ? value : Number(value),
  }));
  setBehaviorIsDemo(false);
};
```

Voice handling must preserve that review-first behavior: update React form
state only after a successful draft response, and call `api.saveBehavior(...)`
only from the existing Save profile submission.

## Testing Strategy

- Backend tests inject fake translator and Ollama interfaces; no Sarvam or
  hosted LLM calls occur in automated tests.
- Verify selected locale is passed to STT, transcript language is passed to
  translation, and only normalized English is passed to local Ollama.
- Verify all six locales, explicit values, unknown fields, out-of-range
  values, malformed structured output, provider timeout, and rider mismatch.
- Assert the draft route creates no profile/database write and does not log
  transcript or model content.
- Frontend tests mock microphone permission and `MediaRecorder`; cover start,
  stop, cancel, unsupported browser, permission denial, API errors, and
  preservation of manual values.
- Verify the transcript and extracted fields are reviewable, null fields do
  not overwrite current values, and no save request occurs until the rider
  submits the existing Save profile form.
- Automated checks make no live Sarvam calls. A separate operator smoke test
  may use synthetic, non-sensitive voice phrases.

## Boundaries

- Always:
  - Populate the language selector from `GET /api/v1/voice/languages` and only
    offer locales marked `speech_input` capable.
  - Show a clear notice before recording: audio is sent to Sarvam STT, the
    transcript is sent to Sarvam Translate, and Assura does not persist either.
    Provider processing and retention policies may apply.
  - Use local Ollama only for structured extraction; do not use hosted LLM
    fallback for this rider behavior data.
  - Keep unknown values unchanged, show the transcript and draft, and require
    rider review before the existing save operation.
  - Keep the manual form usable if microphone permission, browser support, or
    a provider is unavailable.
- Ask first:
  - Changing the current STT model, adding languages, saving audio/transcripts,
    changing the existing profile-save contract, or adding dependencies.
- Never:
  - Auto-save, auto-submit recommendations, invent or clamp values, or log
    audio, transcripts, translations, or model output.
  - Send behavior data to Groq/OpenAI or use cloud fallback for extraction.

## Success Criteria

- A rider can choose one of the six catalog languages, record a short statement,
  and receive a populated draft in the existing Cover options form.
- All six fields are represented with correct units and null/missing semantics.
- Existing values remain unchanged when the rider did not state a field.
- The rider sees the transcript and can edit the draft before saving.
- No persistence occurs until the existing Save profile action is submitted.
- Current manual editing, server-side validation, and behavior API contracts
  remain unchanged.
- Focused backend/frontend tests, typecheck, lint, and build pass without
  external provider calls.

## Out of Scope (Deferred)

- Long-form or batch transcription beyond the V1 recording cap.
- Automatic language detection or background recording.
- Saving audio, transcripts, translation text, or draft history.
- Auto-generating recommendations after voice extraction.
- Changing Sarvam STT model or adding languages beyond the selected common five.

## Open Questions

- The 30-second cap is approved. Supporting longer recordings would require a
  separate batch-transcription design.
- The `saaras:v4` model must pass the operator smoke test for the five regional
  languages before release.
