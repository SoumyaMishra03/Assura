# Capability Map Amendment: Multilingual Voice Workflows

Status: proposed
Base map: `spec/capability-map.md`

## Reason

During specification, the user selected Sarvam Translate for both regional
speech-input normalization and policy-audio localization. The approved map has
no shared translation module, so assigning the translator to either downstream
module would make the other depend on a feature-specific module.

## Proposed Module Addition

| Module id | Responsibility | Depends on |
|---|---|---|
| `sarvam-text-translation` | Encapsulate typed, bounded Sarvam Translate requests and safe response/error handling; expose the shared translation interface needed by both downstream workflows. | `voice-language-catalog` |

## Revised Dependencies and Build Order

| Module id | Responsibility | Depends on |
|---|---|---|
| `voice-language-catalog` | Shared locale labels and capability flags. | — |
| `sarvam-text-translation` | Shared translation adapter and typed translation route. | `voice-language-catalog` |
| `cover-options-voice-fill` | Voice transcript normalization and behavior-profile draft extraction. | `voice-language-catalog`, `sarvam-text-translation` |
| `policy-audio-localization` | Translate policy summaries/explanations and synthesize them in the chosen language. | `voice-language-catalog`, `sarvam-text-translation` |

Build order: `voice-language-catalog` → `sarvam-text-translation` →
`cover-options-voice-fill` and `policy-audio-localization` in parallel.

No previously approved module id is renamed. Existing transcription,
synthesis, and behavior-save routes remain unchanged; only additive route(s)
are considered.
