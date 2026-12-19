# Component 1 — Policy Understanding and Recommendations

Owner: **Sanket**  
Branch: **`feature/component-1-policy`**  
Scope: Backend only. Do not implement React screens or modify Component 2.

## Goal and boundaries

Let a rider upload existing policy documents, understand the terms actually present in those documents, and compare relevant products using a behaviour profile. The module must preserve source traceability and clearly identify incomplete/unknown information.

Do not claim that a product has a “better claim rate” unless the source and method are verified. The current SQL products and claim-rate values are synthetic; display/use them only as demo estimates with explicit labels. The module does not submit claims to insurers.

## Dependencies and shared contract

- Start from the agreed, merged backend foundation commit on `main`.
- Use the shared OpenRouter, storage, PostgreSQL, error, job-status, and voice interfaces in `.devin/PLANNING.md`; do not create a second provider client.
- Own only the policy/recommendations module, its tests, and independently named migrations. Ask before changing shared rider or product schema.
- Target proposed routes: `POST /api/v1/policies/documents`, `GET /api/v1/policies/documents/{document_id}`, `GET /api/v1/riders/{rider_id}/policies`, `GET /api/v1/policies/{policy_id}`, `PUT /api/v1/riders/{rider_id}/behavior`, `POST /api/v1/recommendations`.
- Use the shared `VoiceProvider` for policy voice support if/when the policy conversation endpoint is included; never call Sarvam directly from a route.

## Task-by-task implementation

### A. Module and data access

- [ ] Create the policy/recommendation module under the agreed backend layout with routers, schemas, application logic, and repositories/adapters separated.
- [ ] Map to the agreed PostgreSQL tables: `rider_behavior_profiles`, `insurance_products`, `rider_policies`, `policy_documents`, `document_pages`, `policy_clauses`, `policy_category_status`, `policy_summaries`, `recommendation_runs`, and `policy_recommendations`.
- [ ] Enforce rider ownership for document/policy reads and writes. Return 404 for a resource outside the rider's scope where appropriate.
- [ ] Keep transaction boundaries explicit: failed extraction/classification must not leave a document incorrectly marked complete.

### B. Document intake and storage

- [ ] Accept only PDF, DOCX, JPG/JPEG, and PNG. Validate extension, declared MIME type, and file signature; reject mismatches and unsupported/oversized uploads.
- [ ] Make upload size/page limits configurable; use safe generated storage keys, never a user-supplied path.
- [ ] Store original file privately and persist document ID, rider, optional policy ID, display name, original filename, detected format, MIME type, storage key, timestamps, and processing status.
- [ ] Return a stable document ID and status immediately if the shared job mechanism is asynchronous; expose a status read endpoint.

### C. Extraction and page provenance

- [ ] Extract digital PDF text natively first; detect pages with no usable text and OCR only those pages.
- [ ] Extract DOCX paragraphs/tables; preserve reliable page breaks if available, otherwise use a documented logical-page convention rather than inventing physical page numbers.
- [ ] OCR uploaded images; record extraction method and confidence when available.
- [ ] Store page text in `document_pages` with page number, method, confidence, and document reference.
- [ ] Handle empty, encrypted, malformed, huge, or low-quality files with a useful status/error; do not silently classify empty text.

### D. Policy identification and understanding

- [ ] Identify likely policy number, insurer, policyholder, and policy name from available extracted content; do not fabricate fields. Keep uncertain identification explicit and allow rider correction.
- [ ] Group documents only when there is sufficient identifying evidence; support an unclassified/pending policy when not.
- [ ] For each page, call the shared OpenRouter client using a strict Pydantic response model. Extract only clauses present from the nine categories: coverage, exclusions, coverage limits, sub-limits, eligibility, waiting periods, claim conditions, required documents, definitions.
- [ ] Persist each clause's category, exact original wording, plain-language explanation, page/document reference, and extraction provenance.
- [ ] Store an explicit category status for all nine categories per policy. Missing categories must say `Not found in provided documents`; this must not be phrased as “not covered.”
- [ ] Validate model output, retry only bounded transient failures, and surface malformed/low-confidence results for review rather than storing unsupported claims.
- [ ] Generate a concise rider-friendly summary from the extracted facts; preserve source references and distinguish source text from model explanation.

### E. Behaviour-aware recommendation

- [ ] Accept/update validated behaviour inputs from rider-reported or consented platform data: shift hours, night-shift share, rainy-shift share, high-risk-area exposure, and bandh exposure.
- [ ] Persist source and observation window; never infer or silently overwrite user facts.
- [ ] Rank active catalogue products against behaviour and the rider's existing coverage gaps. Return ranked product, suitability score, explanatory rationale, price/limits/waiting period, exclusions, evidence/source for claim-rate figures, and caveats.
- [ ] Keep ranking deterministic/testable where possible; use OpenRouter for explanation only when needed, not as an opaque authority for numeric eligibility or “claim success.”
- [ ] Mark the current seed catalogue and claim-rate basis as synthetic. Do not label those figures verified or use them as real-world recommendations.

### F. API, tests, and acceptance

- [ ] Implement the route contracts from the shared plan with typed Pydantic inputs/outputs, pagination where lists can grow, and consistent errors.
- [ ] Add unit tests for file validation, page extraction routing, category constraints, missing categories, rider isolation, and recommendation ranking.
- [ ] Use fake OCR/OpenRouter/storage adapters in unit tests; add integration tests against a dedicated PostgreSQL test DB.
- [ ] Cover PDF native extraction, scanned-PDF OCR fallback, DOCX extraction, image OCR, unsupported file, MIME/signature mismatch, malformed LLM output, provider timeout, and duplicate/idempotent requests as applicable.
- [ ] Document local setup, required environment variables, route examples, migration/fixture steps, limitations, and sample responses in the PR.
- [ ] Verify `pytest`, lint, formatting, and type checks before requesting review.

## Definition of done

- A rider can upload supported file types and inspect processing status.
- Extracted text is stored page-wise with a traceable extraction method.
- Policy clause retrieval covers all nine categories, including explicit unknown/missing category states and original source references.
- Summary and behaviour-aware ranked recommendations use rider-scoped records and expose synthetic/unverified caveats.
- Automated tests pass without live provider credentials; PostgreSQL integration tests pass on a disposable database.
- No frontend, insurer submission, unsupported coverage assertion, or raw sensitive content in logs is included.
