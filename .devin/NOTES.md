# Assura Backend Build Notes

## Product scope

- Build the backend prototype first. Frontend implementation and frontend integration are explicitly deferred until the backend contracts and flows are working.
- Component 1 (Sanket): policy document ingestion, policy understanding, plain-language explanations, and behaviour-aware policy recommendations.
- Component 2 (you / project owner): voice/text claim intake, evidence capture, policy matching, claim-readiness assessment, and claim logging.
- Claim handling ends at a claim record logged in Assura. The prototype does not send claims to an insurer, decide coverage, or promise approval.
- Sarvam provides speech-to-text and text-to-speech. OpenRouter provides LLM reasoning and structured extraction.
- PostgreSQL is the system of record. `data/assura_prototype.sql` is the current synthetic schema-and-seed reference.

## Important product and data safeguards

- The SQL seed, example policy clauses, insurers, products, claim-rate percentages, rider records, and claim scenarios are fictional demo data.
- Never present synthetic claim rates or an LLM-generated success estimate as verified insurer statistics or a promise of claim approval. Label estimates as illustrative and explain their evidence and uncertainty.
- Preserve original clause text and document/page references alongside every generated explanation or assessment.
- Missing clauses mean “Not found in provided documents,” not “the policy does not cover this.”
- Do not log policy contents, transcripts, credentials, or uploaded file bytes. Keep document/evidence storage private and use opaque storage keys.
- Collect and enforce rider consent for document, voice, location, and behaviour data as applicable. Do not commit `.env` or real credentials; use `.env.example` with placeholders.
- Seed rider IDs are prototype identities only. Real authentication, insurer integration, and compliance sign-off are outside this phase.

## Parallel work and branches

- Complete and merge the shared backend foundation to `main` before creating the two feature branches.
- Branches: `feature/component-1-policy` (Sanket) and `feature/component-2-claims` (you).
- Each owner works inside their module directory and owns its tests. Do not edit the other owner's module or shared startup/config files without coordination.
- Shared interfaces in `PLANNING.md` are the contract. If a change is needed, agree it first and update the contract before changing implementations.
- Avoid concurrent edits to one migration. Component-owned migration files must be additive and independently named; coordinate changes to shared tables before coding.
- Merge Component 1, then Component 2, into `main` after the shared foundation. The integrator handles router registration, end-to-end verification, and conflict resolution.
- Do not force-push, rewrite shared history, or overwrite another owner's work.

## Current implementation assumptions

- Backend stack: Python, FastAPI, Pydantic, SQLAlchemy 2.x, Alembic, PostgreSQL.
- Keep a modular monolith for the hackathon; do not split into microservices.
- Use typed provider adapters for OpenRouter and Sarvam so unit tests can inject fakes.
- Keep slow document extraction and multi-step LLM work out of web request handlers where practical. Select a modest background-job approach during foundation work; do not add Kafka or production-scale infrastructure for this pilot.
- The current SQL file is a bootstrap/demo dump, not a migration system. Once Alembic is introduced, document which artifact is authoritative and keep seed data separate from schema evolution.

## Working agreement

- Each task should end with focused tests, formatting/lint checks, and a short PR note listing changed interfaces, migrations, environment variables, and known limitations.
- Run database integration tests against a dedicated local/test PostgreSQL database, never a developer's important database.
- Keep provider calls behind injected interfaces and test error, timeout, malformed-output, and rate-limit paths with fakes.
- Raise a coordination note before changing common schemas, policy/claim table relationships, route prefixes, or provider interfaces.