# Spec Delta: ClaimGuard Microphone Intake

Status: implemented
Current implementation: `frontend/src/claims/ClaimWorkflow.tsx`

## Objective

Let riders choose either the existing text incident form or direct microphone
voice intake. Remove the user-selected audio-file picker: voice input must be
captured by the browser microphone. Keep text intake, transcript-only review,
and direct voice claim creation available.

## Current Behavior

- The text intake is available as a labeled description form.
- Voice intake asks riders to choose an audio file, then offers direct claim
  creation or transcription-only.
- A transcript can be copied into the text intake for review.

## New Behavior

- Replace the audio file picker with explicit Start recording, Stop, and Cancel
  controls using browser microphone permission and `MediaRecorder`.
- Cap recordings at 30 seconds, matching Sarvam's REST transcription limit;
  show elapsed time and automatic-stop feedback.
- After a recording is stopped, the rider may create a claim directly from the
  captured recording or request a transcript preview.
- Keep the existing "Use in text intake" action so riders can review/edit the
  transcript and submit using the current text workflow.
- The browser sends microphone-captured bytes through the existing multipart
  voice endpoints. No arbitrary audio file selection is exposed.
- Keep raw audio out of Assura persistence and logs. Provide accessible
  permission, recording, cancellation, provider-error, and retry states.

## Success Criteria

- The ClaimGuard screen has working text and microphone paths and no audio file
  input control.
- Permission denial, unsupported recording, stop, cancel, and the 30-second
  cap have deterministic user-visible behavior.
- Direct voice intake uses the existing claim endpoint and idempotency behavior.
- Transcribe-only preserves the transcript for review and transfer to the
  existing text form; it does not create a claim.
- Existing text intake, consent checks, profile review, and claim persistence
  contracts remain unchanged.
- Automated tests mock microphone permissions and recorder events; no live
  provider call is made by tests.

## Boundaries

- Always reuse existing voice and claim endpoints and keep the manual text
  path usable when microphone access is unavailable.
- Ask first before adding new claim APIs, storing recordings, or changing claim
  persistence and consent behavior.
- Never expose a file picker as a voice-input option or auto-submit a transcript
  without rider action.
