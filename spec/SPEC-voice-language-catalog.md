# Spec: voice-language-catalog — V1

Status: implemented

## Objective

Provide one authoritative, typed locale catalog for both multilingual voice
workflows. The Cover options input selector and My policies listening selector
must use the same names and codes, while the catalog identifies which
capabilities are available for each locale.

V1 includes English (India), Hindi, Bengali, Kannada, Tamil, and Telugu:
`en-IN`, `hi-IN`, `bn-IN`, `kn-IN`, `ta-IN`, and `te-IN`. The regional-language
set is the five-language selection confirmed by the user. STT model selection
remains server-configured; the current model is `saaras:v4` as specified in
`spec/SPEC-saaras-v4-stt.md`.

## Tech Stack

- Backend: Python 3.12+, FastAPI, Pydantic v2.
- Frontend: React 18, TypeScript 5, Vite 6.
- Existing provider configuration: Sarvam `saaras:v4` for STT,
  `sarvam-translate:v1` for translation, and `bulbul:v3` for TTS.
- No new runtime dependency and no database changes.

## Commands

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

Development servers remain the existing commands:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

Set-Location frontend
npm run dev
```

## Project Structure

- `backend/app/shared/voice/`: locale catalog and `GET /voice/languages`.
- `backend/app/shared/voice/router.py`: existing voice routes remain intact;
  the catalog route is additive.
- `frontend/src/types.ts`: typed catalog response.
- `frontend/src/api.ts`: typed catalog fetch.
- `backend/tests/unit/`: catalog route and schema tests.
- `frontend/src/api.test.ts`: catalog fetch contract test.

## Code Style

Follow the existing typed API response style and snake_case response fields:

```typescript
export interface VoiceLanguage {
  code: string;
  label: string;
  speech_input: boolean;
  translation: boolean;
  speech_output: boolean;
}
```

The frontend consumes the catalog rather than maintaining separate locale lists
for the two selectors. Keep provider model IDs out of the browser response.

## Testing Strategy

- Backend unit/API tests assert exactly the six V1 locale codes, their labels,
  and capability flags; no Sarvam network call is required.
- Frontend API tests assert `GET /api/v1/voice/languages` is parsed as the
  typed catalog.
- UI tests in dependent modules verify selectors consume these labels and
  disable unavailable actions without breaking text or manual form workflows.
- A manual, non-sensitive provider smoke test verifies `saaras:v4` accepts the
  five selected regional languages before release.

## Boundaries

- Always:
  - Keep the catalog in one backend-owned source and return it through a typed
    read-only route.
  - Require the existing rider header in line with the shared voice router.
  - Preserve current API error envelopes and do not return provider credentials
    or model IDs.
- Ask first:
  - Adding languages, changing the STT model, or changing provider capability
    assumptions.
  - Adding dependencies, persisting locale preferences, or adding a database
    migration.
- Never:
  - Remove or rename existing voice routes.
  - silently substitute a different language when a requested locale is
    unsupported.
  - Log speech, policy text, or credentials.

## Success Criteria

- `GET /api/v1/voice/languages` returns the six confirmed locales with
  `speech_input`, `translation`, and `speech_output` capability flags.
- Both downstream selectors can be populated from this response without
  duplicating locale data in frontend code.
- Existing transcription, synthesis, claim intake, and policy screens retain
  their current routes and contracts.
- Unit tests pass without network access or provider credentials.

## Out of Scope (Deferred)

- Languages beyond the confirmed five regional languages and English.
- Automatic speech-language detection.
- User-selectable TTS voices or a stored language preference.
- Changing the retained STT model in this V1.

## Open Questions

- None for the catalog contract. The STT model update is specified in
  `spec/SPEC-saaras-v4-stt.md`; operator smoke testing remains a release check.
