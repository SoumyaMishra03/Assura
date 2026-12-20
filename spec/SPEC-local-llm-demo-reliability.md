# Spec Delta: Local LLM Demo Reliability

Status: implemented

Consumers: `spec/SPEC-claimguard-microphone-intake.md`,
`spec/SPEC-policy-audio-localization.md`

## Objective

Make the local demo's claim extraction and policy-document classification
complete within the existing request budget without sending rider or policy
content to hosted LLM providers.

## Current Behavior

- Ollama uses `qwen2.5:7b` with a 45-second request timeout and one provider
  retry.
- Claim intake and policy-page classification both use the shared structured
  LLM adapter.
- Cloud fallback is disabled. On local timeout, claim intake returns 503 and
  policy processing enters its background-job retry path.
- Recent logs show both tasks timing out. With a synthetic Hindi claim payload
  and synthetic policy clause, locally installed `qwen2.5:3b` returned
  schema-valid outputs in 18.3 seconds on its first request and 6.0 seconds on
  the following request.

## New Behavior

- Use `qwen2.5:3b` as the local-first model default while retaining the existing
  environment override.
- Give Ollama a separate retry setting defaulting to zero, so a slow local
  inference does not consume two full 45-second attempts. Preserve existing
  hosted-provider retry configuration.
- Keep the 45-second timeout, strict Pydantic structured-output validation,
  and cloud fallback disabled by default.
- Do not change claim, policy, voice, or document API contracts or persist any
  provider prompts/responses.

## Success Criteria

- The default model and Ollama retry count are covered by settings/factory
  tests; `.env.example` and setup documentation describe both settings.
- Mocked timeout tests prove Ollama makes one attempt by default, while hosted
  provider retries remain unchanged.
- Synthetic structured claim extraction and policy-page classification both
  complete locally within the configured 45-second timeout and validate
  against their existing Pydantic response models.
- Existing API behavior, cloud-fallback privacy guard, and database schemas
  remain unchanged.

## Boundaries

- Always: Keep Ollama first, retain strict schema validation, and use synthetic
  content for local smoke checks.
- Ask first: Enable hosted fallback for real rider/policy content or replace
  the local provider with a hosted model.
- Never: Log transcripts, policy page text, prompts, model output, or
  credentials; silently accept malformed model output.

## Out of Scope (Deferred)

- Hardware/GPU configuration and model fine-tuning.
- Changing background-job retry policy or API timeout contracts.
- Production model selection and accuracy benchmarking beyond this prototype.

## Open Questions

- None. The user approved using the installed `qwen2.5:3b` model and the
  Ollama-specific zero-retry default.
