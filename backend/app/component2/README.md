# Component 2 — Claim Preparation

Component 2 helps a delivery rider record an incident, organize evidence, compare
the incident with their own policy documents, review preparation gaps, and log a
claim package locally in Assura. It does **not** submit a claim to an insurer,
decide coverage, or promise approval.

## Contracts

All routes use the configured API prefix (default `/api/v1`), UUID identifiers,
snake_case JSON, ISO-8601 timestamps, and `X-Rider-Id`. A resource owned by
another rider returns `404`. Every operation uses the shared error envelope.

| Method | Path | Behavior |
| --- | --- | --- |
| `POST` | `/claims/intake` | Extract a profile from text or a transcript. |
| `POST` | `/claims/intake/voice` | Transcribe audio through the injected `VoiceProvider`, then persist a claim-specific voice session/turns. |
| `GET` | `/claims/{claim_id}` | Read the rider's original description/transcript, profile, evidence metadata, and assessment status. |
| `PATCH` | `/claims/{claim_id}` | Correct structured incident fields and invalidate stale readiness. |
| `POST` | `/claims/{claim_id}/evidence` | Validate, privately store, and deduplicate evidence. |
| `POST` | `/claims/{claim_id}/assess` | Queue or run policy matching and readiness synthesis. |
| `GET` | `/claims/{claim_id}/readiness` | Poll job status and retrieve the latest versioned report. |
| `POST` | `/claims/{claim_id}/log` | Transactionally record a local `logged` state. |

### Text intake

Clients should generate an `Idempotency-Key` once per user intent and reuse it
for retries. The same rider/key and same normalized request returns the existing
claim; reusing the key with a different request returns `409 idempotency_key_reused`.

```bash
curl -X POST http://localhost:8000/api/v1/claims/intake \
  -H "X-Rider-Id: 11111111-1111-1111-1111-111111111111" \
  -H "Idempotency-Key: incident-2026-11-18-01" \
  -H "Content-Type: application/json" \
  -d '{"description":"I slipped during a delivery shift and hurt my wrist.","source_channel":"text","language_code":"en-IN"}'
```

Voice intake can be sent as audio directly:

```bash
curl -X POST http://localhost:8000/api/v1/claims/intake/voice \
  -H "X-Rider-Id: 11111111-1111-1111-1111-111111111111" \
  -H "Idempotency-Key: incident-audio-01" \
  -F language_code=en-IN \
  -F "file=@incident.wav;type=audio/wav"
```

The voice route calls only the shared `VoiceProvider` protocol. It stores the
transcript as a rider turn and a short assistant follow-up turn; raw audio is
not persisted. Rider consent must be `granted` before claim details are saved.
If Sarvam returns a confidence score below `ASSURA_SARVAM_MIN_CONFIDENCE`
(default `0.5`), intake is rejected with `422 transcription_confidence_too_low`
so the rider can retry or use text.
The text endpoint also accepts a transcript with `source_channel: "voice"` or
`"mixed"` when a client already used `/voice/transcriptions`.

### Evidence

Uploads support PDF, DOCX, JPG/JPEG, PNG, JSON, and UTF-8 TXT. The backend
checks size, extension, declared MIME type, and file signature/encoding. Files
are stored under generated opaque keys through shared private storage. The
original basename and evidence metadata are retained; verification starts as
`pending` and is never inferred from upload. A repeated SHA-256 for the same
claim returns the existing evidence record without saving another file.

Incident-based checklist entries are recommendations unless a supplied policy
clause explicitly identifies a required document. If required-document terms
are missing from uploaded policy text, the checklist says `unknown`; it does
not treat the missing text as proof of no coverage.

### Readiness and local logging

`POST /claims/{claim_id}/assess` reuses the durable SQL job queue. A durable
request returns `202` with a job ID and a readiness `Location`; use
`GET /claims/{claim_id}/readiness` to poll. Inline test mode may return a
completed report synchronously. New evidence or corrected details changes the
input fingerprint; changed policy context does too. A changed fingerprint makes
the old report `stale`; prior report and assessment versions remain available
in storage.

Matching reads only current-rider policies through the `PolicyContextReader`
interface, checks policy periods/status deterministically, and uses the shared
Ollama-first structured LLM chain for bounded clause interpretation and
report-text synthesis from validated intake, evidence metadata, and cited
assessments. Optional Groq then OpenAI fallback is disabled by default and is
for synthetic local-demo data only. Every cited clause must belong to the
provided rider-owned policy context; citations include document, page, and
extraction method/confidence when available. Fit scores are relative policy-fit
indices, **not approval likelihoods**; new reports do not calculate a
percentage. Readiness bands are qualitative.

`POST /claims/{claim_id}/log` requires an incident type and non-empty summary.
It records `logged_at`, changes local status transactionally, and returns the
selected policy rationale (if any), report version, caveats, and remaining
gaps. This operation has no insurer, broker, Paytm, or payment-provider call.

Supported claim states and transitions:

```text
draft -> intake
intake -> evidence_needed | ready_for_review | logged
evidence_needed -> intake | ready_for_review | logged
ready_for_review -> intake | evidence_needed | logged
logged -> closed
```

Invalid transitions return `409 invalid_claim_transition`.

## Persistence, audit, and logging

Alembic migration `0003_component2_tracking` adds claim update/job references,
intake idempotency fingerprints, evidence content hashes, versioned policy
assessments, readiness job/fingerprint metadata, and append-only `claim_events`.
`data/assura_prototype.sql` carries the matching standalone schema and synthetic
data.

Operational JSON logs are emitted to terminal stdout and to the configured
rotating file (default `var/logs/assura.jsonl`, relative to the backend working
directory). Set `ASSURA_LOG_FILE`, `ASSURA_LOG_MAX_BYTES`, and
`ASSURA_LOG_BACKUP_COUNT` to configure the file sink. Claim event records store
safe identifiers, actor/event type, state transitions, report version, and
non-sensitive metadata in PostgreSQL.

Logs and audit metadata must never include rider names or phone numbers,
descriptions, transcripts, policy clause text, evidence content, API keys,
authorization values, or provider request/response bodies.

## Prototype limitations

- `X-Rider-Id` is a prototype identity header, not production authentication.
- LLM extraction/matching is not actuarially validated; humans must verify
  facts and citations against complete policy documents.
- Uploaded evidence is not verified or accepted by an insurer.
- Private files use configured local storage; production deployment needs a
  hardened private object store and retention policy.
- Local logging means recording a prepared claim in Assura only. It is not a
  claim submission or insurer acknowledgement.
