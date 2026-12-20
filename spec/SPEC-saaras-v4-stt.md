# Spec Delta: Sarvam STT Model Upgrade

Status: implemented
Base: `spec/SPEC-voice-language-catalog.md`,
`spec/SPEC-cover-options-voice-fill.md`

## Objective

Replace the retained `saarika:v2` transcription model after a real Hindi
smoke test returned a provider rejection. Sarvam's current REST documentation
recommends `saaras:v4`; use its explicit `transcribe` mode while preserving the
existing voice routes and response contract.

## Current Behavior

- `SarvamVoiceProvider` sends the configured STT model and language to
  `/speech-to-text` without a mode.
- The default and local `.env` value are `saarika:v2`.
- Provider rejections are mapped to a generic application error without
  logging the upstream status.

## New Behavior

- Default `ASSURA_SARVAM_STT_MODEL` to `saaras:v4`; preserve the environment
  override so operators can configure the model.
- Send `mode=transcribe` for the existing user-selected language.
- Log the upstream HTTP status for rejection and temporary-unavailable cases.
  Never log response bodies, transcripts, audio, API keys, or other credentials.
- Preserve existing transcription input/output types, route paths, and error
  envelopes.

## Success Criteria

- Mocked provider tests verify `saaras:v4`, `mode=transcribe`, and the selected
  `language_code` in the multipart request.
- Rejection logs expose the upstream HTTP status but not provider response
  text or credentials.
- Existing speech, claim intake, and voice-fill contracts remain unchanged.
- No automated test makes a live Sarvam call.
- A short, synthetic Hindi phrase succeeds in an operator smoke test before
  release.

## Boundaries

- Always preserve the server-side credential and avoid logging audio or text.
- Ask first before changing STT routes, response schemas, language catalog, or
  introducing another provider.
- Never route STT data to hosted LLM fallback.
