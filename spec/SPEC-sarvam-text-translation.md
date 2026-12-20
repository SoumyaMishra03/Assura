# Spec: sarvam-text-translation — V1

Status: implemented
Capability map: `spec/capability-map.md`

## Objective

Provide a shared, typed translation adapter for the two downstream voice
workflows. It translates short user-selected text through Sarvam Translate
without persisting or logging the text. Voice autofill uses it to normalize
regional-language transcripts to English before local Ollama extraction.
Policy audio uses it to translate English summaries and clause explanations
into a selected listening language.

The interface is limited to English (India), Hindi, Bengali, Kannada, Tamil,
and Telugu from `voice-language-catalog`. It uses the configured
`sarvam-translate:v1` model and keeps existing transcription, synthesis, and
behavior-save contracts unchanged.

## Tech Stack

- Backend: Python 3.12+, FastAPI, Pydantic v2, HTTPX.
- Frontend client: React 18, TypeScript 5, Vite 6.
- Provider: Sarvam REST API at `https://api.sarvam.ai/translate`, authenticated
  with the existing Sarvam subscription key.
- No provider SDK, database table, cache, or new dependency.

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

Development commands remain the existing commands:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

Set-Location frontend
npm run dev
```

## Project Structure

- `backend/app/shared/providers/`: injected Sarvam translation adapter.
- `backend/app/shared/voice/`: typed `POST /voice/translations` route and
  request/response models.
- `backend/app/shared/core/config.py` and `backend/.env.example`: configurable
  Sarvam translation model ID.
- `frontend/src/types.ts` and `frontend/src/api.ts`: typed translation request
  and client method.
- `backend/tests/unit/`: mock-transport tests for request mapping, limits,
  response parsing, and safe provider errors.
- `backend/tests/unit/test_voice_api.py` and `frontend/src/api.test.ts`: route
  and frontend contract tests.

## Interface

### HTTP

`POST /api/v1/voice/translations` requires the existing `X-Rider-Id` header.
The request is:

```json
{
  "text": "Policy explanation text",
  "source_language_code": "en-IN",
  "target_language_code": "hi-IN"
}
```

Both language codes must be present in the shared catalog and marked as
translation-capable. `text` is required, non-blank, and limited to 2,000
characters. The response is a direct typed object:

```json
{
  "translated_text": "Translated policy explanation",
  "source_language_code": "en-IN",
  "target_language_code": "hi-IN"
}
```

If source and target codes match, return the original text without a provider
request. The route never persists the request or response. Callers split longer
content at semantic section boundaries and translate each bounded segment.

### Provider Request

The adapter maps the application `text` field to Sarvam's `input` field and
sends `input`, `source_language_code`, `target_language_code`, and the
configured model. It parses `translated_text` from the provider response.
Authentication, status mapping, timeout handling, and HTTP transport remain
inside the adapter.

## Code Style

Follow the existing typed client and request-wrapper style:

```typescript
translate: (text: string, sourceLanguageCode: string, targetLanguageCode: string) =>
  request<TranslationOut>("/voice/translations", {
    method: "POST",
    body: JSON.stringify({
      text,
      source_language_code: sourceLanguageCode,
      target_language_code: targetLanguageCode,
    }),
  }),
```

Use Pydantic models for validation, injected HTTPX transports for tests, and
the existing structured error envelope. Never log request text, translated
text, provider response bodies, or credentials.

## Testing Strategy

- Backend unit tests use `httpx.MockTransport`; they assert the endpoint,
  `api-subscription-key` header, configured model, request field mapping, and
  successful response mapping.
- Test same-language short-circuit, unsupported locales, blank/overlong text,
  malformed responses, timeouts, HTTP 4xx, 429, and 5xx.
- Assert logs expose only safe metadata such as upstream status and language
  codes; they must not contain either input or output text.
- Frontend API tests assert route, rider header, JSON body, typed result, and
  structured error behavior.
- Automated tests make no live Sarvam calls. A separate operator smoke test
  may use a short, synthetic/non-sensitive phrase.

## Boundaries

- Always:
  - Use only locales returned as translation-capable by the shared catalog.
  - Keep the Sarvam credential server-side.
  - Send text only after a user initiates voice autofill or policy listening.
  - Preserve the exact source text in the UI; label translated policy text as
    an AI translation and retain the original policy disclaimer.
  - Map provider errors to safe typed errors without exposing response bodies.
- Ask first:
  - Adding languages, changing the translation provider/model, introducing
    persistence/caching, or changing existing voice route contracts.
  - Sending raw policy documents, full original clause text, or additional
    rider data to Sarvam beyond the selected text segments.
- Never:
  - Log or persist transcripts, policy text, translations, or credentials.
  - Treat translated wording as authoritative over the source policy.
  - Use LLM cloud fallback for the behavior extraction step.

## Success Criteria

- Valid supported-language requests call Sarvam Translate with the exact
  configured model and return `translated_text`.
- Same-language requests return unchanged text without contacting Sarvam.
- Unsupported languages and text over 2,000 characters fail with a safe
  validation response before any provider request.
- Provider timeout, malformed response, authentication/rejection, quota, and
  outage cases return typed errors without leaking text or secrets.
- Existing voice routes and behavior-profile persistence remain unchanged.
- Unit/API tests pass without live credentials or network access.

## Out of Scope (Deferred)

- Translating or uploading complete policy documents.
- Languages outside the six confirmed locales.
- Automatic language detection, style/tone controls, and code-mixed rewriting.
- Persisting translations, caching, or batch translation jobs.
- Changing the retained STT model or enabling cloud LLM fallback.

## Open Questions

- None for the V1 interface. The Sarvam account must have access to
  `sarvam-translate:v1`; this is verified by an operator smoke test, not by
  automated tests.
