# Assura Backend Execution Checklist

This is the cross-team checklist. Detailed owner checklists are in `TASKS_COMPONENT_1.md` (Sanket) and `TASKS_COMPONENT_2.md` (you). Frontend work is intentionally excluded.

## Phase 0 — Agree and freeze shared contracts

- [ ] Review `.devin/PLANNING.md` and agree on routes, table ownership, OpenRouter/Sarvam interfaces, rider scoping, error envelope, and background-job behavior.
- [ ] Confirm `data/assura_prototype.sql` is synthetic-only and decide how Alembic migrations and fixture loading will stay aligned with it.
- [ ] Confirm no provider submission is in scope; claims are logged locally only.

## Phase 1 — Shared backend foundation (owner/integrator, merge to `main` first)

- [ ] Create the Python/FastAPI backend skeleton, settings, dependency management, lint/type/test commands, and health endpoints.
- [ ] Connect SQLAlchemy to PostgreSQL; configure Alembic and a fresh disposable test database.
- [ ] Implement shared typed OpenRouter and Sarvam adapters with timeouts, safe errors, and injectable fakes.
- [ ] Define shared response/error schemas and the `PolicyContextReader` interface used by claims.
- [ ] Choose the smallest acceptable background-job approach for OCR/LLM work; document status, retry, timeout, and failure behavior.
- [ ] Add a placeholder `.env.example`; confirm `.env` remains ignored and no secrets are committed.
- [ ] Merge/tag the common base. Only then create the component branches from the same `main` commit.

## Phase 2 — Parallel component implementation

- [ ] Sanket completes `.devin/TASKS_COMPONENT_1.md` on `feature/component-1-policy`.
- [ ] You complete `.devin/TASKS_COMPONENT_2.md` on `feature/component-2-claims`.
- [ ] Both owners keep code within owned module directories; shared files/contracts and migrations require coordination.
- [ ] Both owners run focused tests and report changed routes, migrations, environment variables, assumptions, and known limitations.

## Phase 3 — Merge and integrated backend verification

- [ ] Review each branch for rider ownership checks, safe file handling, provider failure handling, source traceability, and tests.
- [ ] Merge Component 1 to latest `main`; then merge Component 2. Resolve conflicts without dropping either owner's work.
- [ ] Register both routers and the shared voice router in the FastAPI application.
- [ ] Apply migrations and fixtures to a fresh local/test PostgreSQL database.
- [ ] Run the end-to-end walkthrough in `.devin/PLANNING.md`, including cross-rider access rejection and log-only claim behavior.
- [ ] Record backend API usage and sample payloads for the future frontend; do not build the frontend yet.
- [ ] Do not declare frontend integration ready until all backend acceptance checks pass.

## Phase 4 — Pilot hardening before real rider data

- [ ] Validate policy content, insurer/product data, and all claim-rate sources with partners; remove or visibly label demo-only metrics.
- [ ] Review consent, retention/deletion, access control, privacy, and regulatory obligations with the appropriate partner/compliance owner.
- [ ] Define database backup/restore, deployment rollback, service availability, monitoring/alert thresholds, and production secret management.
- [ ] Load-test representative upload, extraction, LLM, and claim flows; tune worker concurrency and upload limits.