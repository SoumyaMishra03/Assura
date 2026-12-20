# Spec: policy-audio-localization — V1

Status: implemented
Capability map: `spec/capability-map.md`
Dependencies: `voice-language-catalog`, `sarvam-text-translation`

## Objective

Let a delivery rider listen to the existing plain-language policy summary in a
language they choose, and optionally hear an individual clause's existing
simplified explanation. This adds a listening-language selector to the current
My policies detail view without replacing its source text, citations, or
navigation.

The rider explicitly starts each listen action. English uses the existing
Sarvam TTS path directly. For a regional language, Assura translates only the
selected plain-language summary/explanation segments through the approved
Sarvam Translate adapter, then synthesizes them through the existing Sarvam TTS
route. This provider choice is the already-approved `sarvam-text-translation`
decision; it does not enable hosted LLM fallback.

### Assumptions

1. The selector offers the six locales returned by
   `GET /api/v1/voice/languages` where `speech_output` is true, with `en-IN`
   selected by default.
2. Summary audio contains `summary_text`, the existing coverage, exclusion,
   and condition highlights, and the summary/policy disclaimer. Each clause
   explanation has its own listen action using `simplified_explanation` and
   optional spoken category/page context.
3. Original clause text, raw policy documents, rider identifiers beyond the
   existing request header, and any other policy fields are not sent to
   Sarvam Translate or TTS.
4. Each semantic section is split as needed so translation and synthesis
   requests remain within their existing 2,000-character limit. The resulting
   audio segments play sequentially and can be stopped by the rider.
5. Translated wording is for accessibility only; the unchanged source text,
   citations, and disclaimers remain visible beside the audio controls.

## Tech Stack

- Frontend: React 18, TypeScript 5, Vite 6, existing HTML audio element and
  object-URL playback; no new runtime dependency.
- Backend: Python 3.12+, FastAPI, Pydantic v2, existing Sarvam Translate and
  Sarvam voice provider adapters.
- Provider configuration: existing `sarvam-translate:v1` and
  `bulbul:v3`/`shubh` settings.
- Storage: no database changes, caching, or audio/translation persistence.

## Commands

From the repository root in PowerShell:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/unit/test_voice_api.py tests/unit/test_sarvam_translation.py tests/unit/test_policies_api.py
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

- `frontend/src/App.tsx`: add the listening-language selector and localized
  playback controls to the existing policy detail summary and explanation
  sections.
- `frontend/src/api.ts`: reuse `api.voiceLanguages`, `api.translate`, and
  `api.synthesize`; do not alter their existing request/response contracts.
- `frontend/src/types.ts`: reuse the existing voice-language and translation
  types unless an additive playback-state type is needed.
- `backend/app/shared/voice/router.py`: reuse the existing
  `/voice/languages`, `/voice/translations`, and `/voice/syntheses` routes.
- `backend/app/shared/providers/`: reuse the injected translation and voice
  provider adapters; no feature-specific Sarvam HTTP client.
- `frontend/src/App.test.tsx`, `frontend/src/api.test.ts`, and
  `backend/tests/unit/`: mock audio, translation, and provider interactions;
  do not make live provider calls.

## Interface

### Existing Routes Reused Unchanged

- `GET /api/v1/voice/languages` supplies output-capable locales.
- `POST /api/v1/voice/translations` accepts one non-blank text segment up to
  2,000 characters, source `en-IN`, and a supported target locale.
- `POST /api/v1/voice/syntheses` accepts one text segment up to 2,000
  characters and a `language_code`; it returns audio bytes.
- Both routes retain the existing `X-Rider-Id` header requirement, typed
  error envelope, and provider adapters. No new backend route is needed.

### My policies Interaction

- Keep the original summary, highlights, simplified clause explanations,
  source citations, and disclaimers visible as they are today.
- Add a labeled **Listen in** selector next to the existing summary Listen
  control. Changing the selection does not make a provider call or autoplay.
- The summary Listen control speaks the summary, available highlights, and
  disclaimer in order. Each simplified clause explanation may be played
  individually in the selected language; original clause wording is not
  included in the audio request.
- Before the controls, show a concise notice that regional listening sends the
  selected plain-language text to Sarvam Translate and Sarvam TTS, and that
  provider processing policies may apply.
- Show the selected language and a clear loading/error state. Stop current
  playback when the rider starts another audio request or changes policy.
- Play segments sequentially in the existing audio element. Revoke generated
  object URLs after use and on cleanup. A failed translation or synthesis
  stops that playback request and offers a retry; it never changes the
  displayed source text.

## Code Style

Use the existing typed API client and keep provider orchestration in the
existing playback flow:

```typescript
const localizedText =
  languageCode === "en-IN"
    ? segment
    : (await api.translate(segment, "en-IN", languageCode)).translated_text;
const audioUrl = await api.synthesize(localizedText, languageCode);
```

Keep language capabilities data-driven from the catalog. Split long content
at summary/highlight/explanation boundaries and then at sentence boundaries;
never send a segment over the route's character limit. Do not log request text,
translated text, provider response content, or audio data.

## Testing Strategy

- Backend unit tests use mock transport/fake providers for translation and TTS;
  no test calls Sarvam or writes policy data.
- Reuse translation route tests for supported/unsupported locales, blank or
  overlong segments, same-language short-circuit, malformed responses,
  provider errors, and safe logging.
- Frontend tests verify catalog-driven output-language options, English
  short-circuit, regional translate-before-synthesize ordering, segment
  playback order, stop/revoke behavior, structured errors, and source text
  remaining unchanged.
- Test a summary with no highlights and a clause explanation with citation
  context; ensure the policy disclaimer remains available in the source view
  and in summary narration.
- Run all commands above. Manual provider smoke tests, if run, use short
  synthetic, non-sensitive text only.

## Boundaries

- Always:
  - Offer only catalog locales with `speech_output: true`.
  - Make external translation and synthesis calls only after the rider starts
    a listen action.
  - Send only the selected plain-language summary/highlight/explanation
    segments; keep original clause text and documents out of provider requests.
  - Label regional audio as an AI translation and preserve the original
    wording, citations, and disclaimer in the UI.
  - Avoid persistence and logging of policy text, translations, audio, and
    credentials; keep playback state in memory and revoke object URLs.
  - Keep the current API contracts, visual language, and English behavior.
  - Treat `X-Rider-Id` as prototype scoping, not authentication; require real
    authentication and provider-cost limits before public exposure.
- Ask first:
  - Adding languages/providers, changing existing voice route contracts,
    sending original clause wording or raw policy documents, adding caching or
    persistence, or adding a runtime dependency.
- Never:
  - Replace or hide source policy wording with a translation.
  - Present translated audio as authoritative policy text, legal advice, or an
    insurer decision.
  - Use hosted LLM fallback or persist policy audio/translation results.

## Success Criteria

- The policy detail view offers a labeled listening-language selector sourced
  from the shared catalog and defaults to English.
- English listening skips translation and uses the existing TTS route.
- Regional listening translates each bounded selected segment before TTS, then
  plays generated audio in the selected language.
- Summary audio includes available highlights and the disclaimer; individual
  clause audio uses only its simplified explanation and optional category/page
  context.
- Original clause text, citations, disclaimers, and manual reading remain
  visible and unchanged. No full policy or original clause text is sent to
  translation or synthesis.
- Audio can be stopped; failed requests produce an accessible retryable error;
  playback object URLs are cleaned up.
- Automated tests use mocks only, existing voice contracts remain unchanged,
  and frontend tests, typecheck, build, backend focused tests, Ruff, and
  formatting checks pass.

## Out of Scope (Deferred)

- Translating or synthesizing full policy documents or original clause text.
- Automatic language detection, autoplay, audio downloads, and offline
  playback.
- Persisting, caching, or sharing translation/audio artifacts.
- New backend endpoints, provider SDKs, voice selection controls, or
  subscription/billing logic.
- Additional locales or changing the existing STT/TTS/translation providers.

## Open Questions

- None for V1. Sarvam model/key availability and supported-locale behavior
  require an operator smoke test before release; automated tests remain fully
  mocked.
