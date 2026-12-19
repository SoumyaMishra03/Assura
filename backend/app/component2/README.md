# Component 2 placeholder

This directory is reserved for the Component 2 claims module
(`claims/` per `.devin/PLANNING.md`: voice/text claim intake, evidence capture,
policy matching, claim-readiness assessment, and claim logging).

Only shared foundation code and Component 1 are implemented on this branch.
Component 2 owns the `voice_sessions`, `voice_turns`, `claims`, `claim_evidence`,
`claim_policy_assessments`, and `claim_readiness_reports` tables (whose schema
already exists through the shared migrations).
