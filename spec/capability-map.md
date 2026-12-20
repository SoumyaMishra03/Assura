# Capability Map: Multilingual Voice Workflows

Status: approved (amended)

| Module id | Responsibility | Depends on |
|---|---|---|
| `voice-language-catalog` | Provide one shared set of locale labels and capabilities for speech input, translation, and speech output. | — |
| `sarvam-text-translation` | Encapsulate bounded Sarvam Translate requests, safe response/error handling, and the shared translation interface. | `voice-language-catalog` |
| `cover-options-voice-fill` | Capture rider speech, transcribe and normalize it, extract a behavior-profile draft, and place that draft into the existing form for review and save. | `voice-language-catalog`, `sarvam-text-translation` |
| `policy-audio-localization` | Let riders select a language for policy audio; translate existing summaries and clause explanations, then synthesize them without replacing source text or provenance. | `voice-language-catalog`, `sarvam-text-translation` |

Build order: `voice-language-catalog` → `sarvam-text-translation` →
`cover-options-voice-fill` and `policy-audio-localization` in parallel.

## Shared Constraints

- Preserve the existing React visual language and FastAPI module structure.
- Keep existing routes and request/response contracts unchanged; add routes only
  where the capability needs them.
- Do not persist voice recordings, transcripts, translation results, or drafts.
- Voice-filled behavior values remain a rider-reviewed draft until saved through
  the existing behavior-profile flow.
