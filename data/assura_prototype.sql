-- Assura prototype PostgreSQL schema and synthetic seed data.
-- Safe to load into a fresh database. This dump does not drop existing objects.
-- All people, policy terms, insurer names, claim-rate figures, and incidents below
-- are fictional demo data; they are not real insurance products or underwriting advice.

BEGIN;

CREATE TABLE IF NOT EXISTS riders (
    id UUID PRIMARY KEY,
    full_name TEXT NOT NULL,
    phone_number TEXT NOT NULL UNIQUE,
    email TEXT,
    city TEXT NOT NULL DEFAULT 'Bengaluru',
    preferred_language TEXT NOT NULL DEFAULT 'en-IN',
    consent_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (consent_status IN ('pending', 'granted', 'revoked')),
    consented_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((consent_status <> 'granted') OR consented_at IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS rider_behavior_profiles (
    rider_id UUID PRIMARY KEY REFERENCES riders(id) ON DELETE CASCADE,
    observation_days INTEGER NOT NULL DEFAULT 0 CHECK (observation_days >= 0),
    average_shift_hours NUMERIC(4, 2) CHECK (average_shift_hours BETWEEN 0 AND 24),
    night_shift_pct NUMERIC(5, 2) CHECK (night_shift_pct BETWEEN 0 AND 100),
    rainy_shift_pct NUMERIC(5, 2) CHECK (rainy_shift_pct BETWEEN 0 AND 100),
    high_risk_area_shift_pct NUMERIC(5, 2) CHECK (high_risk_area_shift_pct BETWEEN 0 AND 100),
    monthly_bandh_exposure INTEGER NOT NULL DEFAULT 0 CHECK (monthly_bandh_exposure >= 0),
    profile_source TEXT NOT NULL DEFAULT 'rider_reported'
        CHECK (profile_source IN ('rider_reported', 'partner_platform', 'synthetic_demo')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS insurance_products (
    id UUID PRIMARY KEY,
    product_code TEXT NOT NULL UNIQUE,
    insurer_name TEXT NOT NULL,
    product_name TEXT NOT NULL,
    coverage_type TEXT NOT NULL
        CHECK (coverage_type IN ('accident', 'hospitalization', 'income_protection', 'vehicle_assistance', 'bundle')),
    description TEXT NOT NULL,
    monthly_premium_inr NUMERIC(10, 2) NOT NULL CHECK (monthly_premium_inr >= 0),
    coverage_limit_inr NUMERIC(12, 2) CHECK (coverage_limit_inr >= 0),
    waiting_period_days INTEGER NOT NULL DEFAULT 0 CHECK (waiting_period_days >= 0),
    claim_rate_pct NUMERIC(5, 2) CHECK (claim_rate_pct BETWEEN 0 AND 100),
    claim_rate_basis TEXT NOT NULL DEFAULT 'synthetic_demo'
        CHECK (claim_rate_basis IN ('synthetic_demo', 'verified_insurer_data', 'not_available')),
    eligible_conditions JSONB NOT NULL DEFAULT '[]'::jsonb,
    exclusions JSONB NOT NULL DEFAULT '[]'::jsonb,
    active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS rider_policies (
    id UUID PRIMARY KEY,
    rider_id UUID NOT NULL REFERENCES riders(id) ON DELETE CASCADE,
    product_id UUID REFERENCES insurance_products(id) ON DELETE SET NULL,
    policy_number TEXT NOT NULL,
    insurer_name TEXT NOT NULL,
    policy_name TEXT NOT NULL,
    policyholder_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'expired', 'cancelled', 'pending_review', 'unknown')),
    start_date DATE,
    end_date DATE,
    premium_amount_inr NUMERIC(10, 2) CHECK (premium_amount_inr >= 0),
    currency CHAR(3) NOT NULL DEFAULT 'INR',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (rider_id, policy_number),
    CHECK (end_date IS NULL OR start_date IS NULL OR end_date >= start_date)
);

CREATE TABLE IF NOT EXISTS policy_documents (
    id UUID PRIMARY KEY,
    rider_id UUID NOT NULL REFERENCES riders(id) ON DELETE CASCADE,
    rider_policy_id UUID REFERENCES rider_policies(id) ON DELETE SET NULL,
    document_name TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    detected_format TEXT NOT NULL
        CHECK (detected_format IN ('pdf', 'docx', 'jpg', 'jpeg', 'png')),
    mime_type TEXT NOT NULL,
    storage_key TEXT NOT NULL,
    document_status TEXT NOT NULL DEFAULT 'uploaded'
        CHECK (document_status IN ('uploaded', 'extracting', 'extracted', 'classified', 'failed')),
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (storage_key !~ '^[A-Za-z]:[/\\]')
);

CREATE TABLE IF NOT EXISTS document_pages (
    id UUID PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES policy_documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    extraction_method TEXT NOT NULL
        CHECK (extraction_method IN ('native_pdf', 'docx_parser', 'ocr', 'vision_ocr', 'manual_demo')),
    extracted_text TEXT NOT NULL,
    extraction_confidence NUMERIC(4, 3) CHECK (extraction_confidence BETWEEN 0 AND 1),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (document_id, page_number)
);

CREATE TABLE IF NOT EXISTS policy_clauses (
    id UUID PRIMARY KEY,
    rider_policy_id UUID NOT NULL REFERENCES rider_policies(id) ON DELETE CASCADE,
    document_page_id UUID NOT NULL REFERENCES document_pages(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK (category IN (
        'coverage', 'exclusions', 'coverage_limits', 'sub_limits', 'eligibility',
        'waiting_periods', 'claim_conditions', 'required_documents', 'definitions'
    )),
    original_text TEXT NOT NULL,
    simplified_explanation TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS policy_category_status (
    rider_policy_id UUID NOT NULL REFERENCES rider_policies(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK (category IN (
        'coverage', 'exclusions', 'coverage_limits', 'sub_limits', 'eligibility',
        'waiting_periods', 'claim_conditions', 'required_documents', 'definitions'
    )),
    found_in_documents BOOLEAN NOT NULL,
    status_note TEXT NOT NULL,
    PRIMARY KEY (rider_policy_id, category),
    CHECK (found_in_documents OR status_note = 'Not found in provided documents')
);

CREATE TABLE IF NOT EXISTS policy_summaries (
    id UUID PRIMARY KEY,
    rider_policy_id UUID NOT NULL UNIQUE REFERENCES rider_policies(id) ON DELETE CASCADE,
    summary_text TEXT NOT NULL,
    important_coverage JSONB NOT NULL DEFAULT '[]'::jsonb,
    important_exclusions JSONB NOT NULL DEFAULT '[]'::jsonb,
    important_conditions JSONB NOT NULL DEFAULT '[]'::jsonb,
    model_provider TEXT NOT NULL DEFAULT 'openrouter',
    model_name TEXT,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS recommendation_runs (
    id UUID PRIMARY KEY,
    rider_id UUID NOT NULL REFERENCES riders(id) ON DELETE CASCADE,
    behavior_snapshot JSONB NOT NULL,
    inputs_source TEXT NOT NULL
        CHECK (inputs_source IN ('rider_reported', 'partner_platform', 'synthetic_demo')),
    generated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS policy_recommendations (
    id UUID PRIMARY KEY,
    recommendation_run_id UUID NOT NULL REFERENCES recommendation_runs(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES insurance_products(id) ON DELETE RESTRICT,
    rank INTEGER NOT NULL CHECK (rank > 0),
    suitability_score NUMERIC(5, 2) NOT NULL CHECK (suitability_score BETWEEN 0 AND 100),
    rationale TEXT NOT NULL,
    coverage_gaps_addressed JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (recommendation_run_id, rank),
    UNIQUE (recommendation_run_id, product_id)
);

CREATE TABLE IF NOT EXISTS voice_sessions (
    id UUID PRIMARY KEY,
    rider_id UUID NOT NULL REFERENCES riders(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK (purpose IN ('policy_help', 'claim_intake')),
    language_code TEXT NOT NULL DEFAULT 'en-IN',
    provider TEXT NOT NULL DEFAULT 'sarvam',
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS voice_turns (
    id UUID PRIMARY KEY,
    voice_session_id UUID NOT NULL REFERENCES voice_sessions(id) ON DELETE CASCADE,
    turn_number INTEGER NOT NULL CHECK (turn_number > 0),
    speaker TEXT NOT NULL CHECK (speaker IN ('rider', 'assistant')),
    transcript TEXT NOT NULL,
    audio_storage_key TEXT,
    stt_provider TEXT,
    tts_provider TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (voice_session_id, turn_number)
);

CREATE TABLE IF NOT EXISTS background_jobs (
    id UUID PRIMARY KEY,
    job_type VARCHAR(100) NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'succeeded', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
    run_after TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_at TIMESTAMPTZ,
    last_error VARCHAR(1000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS claims (
    id UUID PRIMARY KEY,
    rider_id UUID NOT NULL REFERENCES riders(id) ON DELETE CASCADE,
    voice_session_id UUID REFERENCES voice_sessions(id) ON DELETE SET NULL,
    incident_type TEXT NOT NULL
        CHECK (incident_type IN ('accident', 'hospitalization', 'bandh', 'severe_weather', 'breakdown', 'other')),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'intake', 'evidence_needed', 'ready_for_review', 'logged', 'closed')),
    source_channel TEXT NOT NULL DEFAULT 'text'
        CHECK (source_channel IN ('voice', 'text', 'mixed')),
    rider_description TEXT NOT NULL,
    incident_summary TEXT,
    incident_at TIMESTAMPTZ,
    reported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    incident_location TEXT,
    latitude NUMERIC(9, 6) CHECK (latitude BETWEEN -90 AND 90),
    longitude NUMERIC(9, 6) CHECK (longitude BETWEEN -180 AND 180),
    estimated_income_loss_inr NUMERIC(10, 2) CHECK (estimated_income_loss_inr >= 0),
    structured_profile JSONB NOT NULL DEFAULT '{}'::jsonb,
    logged_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    current_assessment_job_id UUID REFERENCES background_jobs(id) ON DELETE SET NULL,
    idempotency_key VARCHAR(100),
    idempotency_fingerprint VARCHAR(64),
    UNIQUE (rider_id, idempotency_key),
    CHECK ((status <> 'logged') OR logged_at IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS claim_evidence (
    id UUID PRIMARY KEY,
    claim_id UUID NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    evidence_type TEXT NOT NULL
        CHECK (evidence_type IN ('photo', 'medical_bill', 'fir', 'platform_shift_log', 'weather_record', 'repair_receipt', 'other')),
    original_filename TEXT NOT NULL,
    storage_key TEXT NOT NULL,
    description TEXT,
    verification_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (verification_status IN ('pending', 'accepted', 'needs_review', 'rejected')),
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    content_sha256 VARCHAR(64),
    UNIQUE (claim_id, content_sha256),
    CHECK (storage_key !~ '^[A-Za-z]:[/\\]')
);

CREATE TABLE IF NOT EXISTS claim_policy_assessments (
    id UUID PRIMARY KEY,
    claim_id UUID NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    rider_policy_id UUID NOT NULL REFERENCES rider_policies(id) ON DELETE CASCADE,
    rank INTEGER NOT NULL CHECK (rank > 0),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    fit_score NUMERIC(5, 2) NOT NULL CHECK (fit_score BETWEEN 0 AND 100),
    estimated_success_likelihood_pct NUMERIC(5, 2)
        CHECK (estimated_success_likelihood_pct BETWEEN 0 AND 100),
    is_recommended BOOLEAN NOT NULL DEFAULT false,
    assessment JSONB NOT NULL DEFAULT '{}'::jsonb,
    rationale TEXT NOT NULL,
    disclaimer TEXT NOT NULL DEFAULT 'AI estimate for preparation only; not an insurer decision or guarantee of claim approval.',
    assessed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (claim_id, rider_policy_id, version),
    UNIQUE (claim_id, version, rank)
);

CREATE TABLE IF NOT EXISTS claim_readiness_reports (
    id UUID PRIMARY KEY,
    claim_id UUID NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    recommended_assessment_id UUID REFERENCES claim_policy_assessments(id) ON DELETE SET NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    readiness_band VARCHAR(40) NOT NULL DEFAULT 'needs_information'
        CHECK (readiness_band IN ('needs_information', 'potentially_ready_for_review', 'no_matching_policy')),
    estimated_success_likelihood_pct NUMERIC(5, 2)
        CHECK (estimated_success_likelihood_pct BETWEEN 0 AND 100),
    supporting_factors JSONB NOT NULL DEFAULT '[]'::jsonb,
    weakening_factors JSONB NOT NULL DEFAULT '[]'::jsonb,
    potential_rejection_risks JSONB NOT NULL DEFAULT '[]'::jsonb,
    missing_evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
    recommended_actions JSONB NOT NULL DEFAULT '[]'::jsonb,
    report_text TEXT NOT NULL,
    disclaimer TEXT NOT NULL DEFAULT 'AI estimate for preparation only; not an insurer decision or guarantee of claim approval.',
    model_provider TEXT NOT NULL DEFAULT 'openrouter',
    model_name TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    source_job_id UUID UNIQUE REFERENCES background_jobs(id) ON DELETE SET NULL,
    source_fingerprint VARCHAR(64),
    UNIQUE (claim_id, version)
);

CREATE TABLE IF NOT EXISTS claim_events (
    id UUID PRIMARY KEY,
    claim_id UUID NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    event_type VARCHAR(80) NOT NULL,
    actor_type VARCHAR(20) NOT NULL CHECK (actor_type IN ('rider', 'assistant', 'system')),
    from_status VARCHAR(40),
    to_status VARCHAR(40),
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_background_jobs_job_type ON background_jobs (job_type);
CREATE INDEX IF NOT EXISTS idx_rider_policies_rider ON rider_policies (rider_id, status);
CREATE INDEX IF NOT EXISTS idx_documents_rider ON policy_documents (rider_id, uploaded_at DESC);
CREATE INDEX IF NOT EXISTS idx_document_pages_document ON document_pages (document_id, page_number);
CREATE INDEX IF NOT EXISTS idx_policy_clauses_policy_category ON policy_clauses (rider_policy_id, category);
CREATE INDEX IF NOT EXISTS idx_recommendation_runs_rider ON recommendation_runs (rider_id, generated_at DESC);
CREATE INDEX IF NOT EXISTS idx_voice_sessions_rider ON voice_sessions (rider_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_claims_rider_status ON claims (rider_id, status, reported_at DESC);
CREATE INDEX IF NOT EXISTS idx_claims_current_assessment_job ON claims (current_assessment_job_id);
CREATE INDEX IF NOT EXISTS idx_claim_evidence_claim ON claim_evidence (claim_id);
CREATE INDEX IF NOT EXISTS idx_claim_assessments_claim_rank ON claim_policy_assessments (claim_id, rank);
CREATE INDEX IF NOT EXISTS idx_claim_assessments_claim_rank_version ON claim_policy_assessments (claim_id, version, rank);
CREATE INDEX IF NOT EXISTS idx_readiness_reports_claim_version ON claim_readiness_reports (claim_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_claim_events_claim_created ON claim_events (claim_id, created_at);

-- Fictional riders. The phone numbers use a reserved-looking demo pattern.
INSERT INTO riders (id, full_name, phone_number, email, city, preferred_language, consent_status, consented_at)
VALUES
    ('10000000-0000-4000-8000-000000000001', 'Arjun Kumar', '+91-90000-00001', 'arjun.demo@example.test', 'Bengaluru', 'kn-IN', 'granted', '2026-11-01 09:00:00+05:30'),
    ('10000000-0000-4000-8000-000000000002', 'Meera Das', '+91-90000-00002', 'meera.demo@example.test', 'Bengaluru', 'hi-IN', 'granted', '2026-11-02 10:30:00+05:30'),
    ('10000000-0000-4000-8000-000000000003', 'Imran Shaikh', '+91-90000-00003', 'imran.demo@example.test', 'Bengaluru', 'en-IN', 'granted', '2026-11-03 08:15:00+05:30')
ON CONFLICT (id) DO NOTHING;

INSERT INTO rider_behavior_profiles
    (rider_id, observation_days, average_shift_hours, night_shift_pct, rainy_shift_pct, high_risk_area_shift_pct, monthly_bandh_exposure, profile_source)
VALUES
    ('10000000-0000-4000-8000-000000000001', 30, 8.25, 35.00, 42.00, 18.00, 1, 'synthetic_demo'),
    ('10000000-0000-4000-8000-000000000002', 21, 6.50, 10.00, 28.00, 12.00, 1, 'synthetic_demo'),
    ('10000000-0000-4000-8000-000000000003', 30, 9.00, 48.00, 36.00, 31.00, 2, 'synthetic_demo')
ON CONFLICT (rider_id) DO NOTHING;

-- Product premiums and claim-rate percentages are invented for the prototype.
INSERT INTO insurance_products
    (id, product_code, insurer_name, product_name, coverage_type, description, monthly_premium_inr,
     coverage_limit_inr, waiting_period_days, claim_rate_pct, claim_rate_basis, eligible_conditions, exclusions)
VALUES
    ('20000000-0000-4000-8000-000000000001', 'DEMO-ACC-01', 'Demo General Insurance', 'Rider Accident Basic', 'accident',
     'Illustrative accident and accidental hospitalization cover for active delivery riders.', 149.00, 200000.00, 0, 82.00, 'synthetic_demo',
     '["Active delivery work", "Identity verification"]'::jsonb, '["Pre-existing illness", "Intoxication"]'::jsonb),
    ('20000000-0000-4000-8000-000000000002', 'DEMO-WX-01', 'Demo General Insurance', 'Rain-Day Income Shield', 'income_protection',
     'Illustrative parametric income support when a predefined local weather threshold is met.', 99.00, 1500.00, 7, 76.00, 'synthetic_demo',
     '["Eligible work shift recorded", "Weather trigger verified"]'::jsonb, '["No eligible shift", "Location outside service area"]'::jsonb),
    ('20000000-0000-4000-8000-000000000003', 'DEMO-VEH-01', 'Sample Mutual Cover', 'Two-Wheeler Assistance', 'vehicle_assistance',
     'Illustrative roadside assistance for a covered delivery vehicle.', 79.00, 5000.00, 0, 88.00, 'synthetic_demo',
     '["Registered two-wheeler", "Incident within service area"]'::jsonb, '["Normal wear and tear", "Unapproved commercial use"]'::jsonb),
    ('20000000-0000-4000-8000-000000000004', 'DEMO-BND-01', 'Sample Mutual Cover', 'Shift Safety Bundle', 'bundle',
     'Illustrative bundle combining accident cover with a limited disruption benefit.', 229.00, 250000.00, 3, 79.00, 'synthetic_demo',
     '["Eligible active shift", "Rider identity verified"]'::jsonb, '["Policy-specific exclusions apply"]'::jsonb)
ON CONFLICT (id) DO NOTHING;

INSERT INTO rider_policies
    (id, rider_id, product_id, policy_number, insurer_name, policy_name, policyholder_name, status, start_date, end_date, premium_amount_inr)
VALUES
    ('30000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001', '20000000-0000-4000-8000-000000000001',
     'DEMO-POL-ARJ-001', 'Demo General Insurance', 'Rider Accident Basic', 'Arjun Kumar', 'active', '2026-10-01', '2027-09-30', 149.00),
    ('30000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002', '20000000-0000-4000-8000-000000000004',
     'DEMO-POL-MEE-001', 'Sample Mutual Cover', 'Shift Safety Bundle', 'Meera Das', 'active', '2026-09-15', '2027-09-14', 229.00),
    ('30000000-0000-4000-8000-000000000003', '10000000-0000-4000-8000-000000000003', NULL,
     'DEMO-POL-IMR-001', 'Unknown Demo Insurer', 'Uploaded Policy - Classification Pending', 'Imran Shaikh', 'pending_review', NULL, NULL, NULL)
ON CONFLICT (id) DO NOTHING;

INSERT INTO policy_documents
    (id, rider_id, rider_policy_id, document_name, original_filename, detected_format, mime_type, storage_key, document_status)
VALUES
    ('40000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001', '30000000-0000-4000-8000-000000000001',
     'Accident policy schedule', 'arjun_demo_policy.pdf', 'pdf', 'application/pdf', 'demo/policies/arjun/policy.pdf', 'classified'),
    ('40000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002', '30000000-0000-4000-8000-000000000002',
     'Shift Safety policy booklet', 'meera_demo_booklet.docx', 'docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'demo/policies/meera/booklet.docx', 'classified'),
    ('40000000-0000-4000-8000-000000000003', '10000000-0000-4000-8000-000000000003', '30000000-0000-4000-8000-000000000003',
     'Uploaded policy scan', 'imran_demo_scan.jpg', 'jpg', 'image/jpeg', 'demo/policies/imran/scan.jpg', 'extracted')
ON CONFLICT (id) DO NOTHING;

INSERT INTO document_pages (id, document_id, page_number, extraction_method, extracted_text, extraction_confidence)
VALUES
    ('50000000-0000-4000-8000-000000000001', '40000000-0000-4000-8000-000000000001', 1, 'native_pdf',
     'SYNTHETIC SAMPLE: Accidental injury during an eligible delivery shift may be covered up to the schedule limit. Claims should be notified within 48 hours.', 0.990),
    ('50000000-0000-4000-8000-000000000002', '40000000-0000-4000-8000-000000000001', 2, 'native_pdf',
     'SYNTHETIC SAMPLE: Excludes intentional injury and incidents involving intoxication. Submit incident details and available medical records.', 0.985),
    ('50000000-0000-4000-8000-000000000003', '40000000-0000-4000-8000-000000000002', 1, 'docx_parser',
     'SYNTHETIC SAMPLE: Eligible active shifts may receive accident assistance. A three-day waiting period applies to the disruption benefit.', 0.995),
    ('50000000-0000-4000-8000-000000000004', '40000000-0000-4000-8000-000000000003', 1, 'ocr',
     'SYNTHETIC SAMPLE: OCR preview; policyholder name appears legible, but insurer, coverage, and limits require rider confirmation.', 0.710)
ON CONFLICT (id) DO NOTHING;

INSERT INTO policy_clauses
    (id, rider_policy_id, document_page_id, category, original_text, simplified_explanation)
VALUES
    ('60000000-0000-4000-8000-000000000001', '30000000-0000-4000-8000-000000000001', '50000000-0000-4000-8000-000000000001', 'coverage',
     'Accidental injury during an eligible delivery shift may be covered up to the schedule limit.',
     'The sample policy may cover accidental injury while you are on an eligible delivery shift.'),
    ('60000000-0000-4000-8000-000000000002', '30000000-0000-4000-8000-000000000001', '50000000-0000-4000-8000-000000000001', 'claim_conditions',
     'Claims should be notified within 48 hours.',
     'The sample wording asks you to notify the insurer within 48 hours.'),
    ('60000000-0000-4000-8000-000000000003', '30000000-0000-4000-8000-000000000001', '50000000-0000-4000-8000-000000000002', 'exclusions',
     'Excludes intentional injury and incidents involving intoxication.',
     'The sample policy does not cover intentional injury or incidents involving intoxication.'),
    ('60000000-0000-4000-8000-000000000004', '30000000-0000-4000-8000-000000000001', '50000000-0000-4000-8000-000000000002', 'required_documents',
     'Submit incident details and available medical records.',
     'Prepare an incident description and any available medical records.'),
    ('60000000-0000-4000-8000-000000000005', '30000000-0000-4000-8000-000000000002', '50000000-0000-4000-8000-000000000003', 'eligibility',
     'Eligible active shifts may receive accident assistance.',
     'Accident assistance applies only to shifts that meet the policy eligibility rules.'),
    ('60000000-0000-4000-8000-000000000006', '30000000-0000-4000-8000-000000000002', '50000000-0000-4000-8000-000000000003', 'waiting_periods',
     'A three-day waiting period applies to the disruption benefit.',
     'The disruption benefit does not start until the three-day waiting period has passed.')
ON CONFLICT (id) DO NOTHING;

-- Store all nine categories per identified policy; missing categories are explicit,
-- not interpreted as proof that a real policy has no such clause.
INSERT INTO policy_category_status (rider_policy_id, category, found_in_documents, status_note)
SELECT p.id, c.category, EXISTS (
    SELECT 1 FROM policy_clauses pc
    WHERE pc.rider_policy_id = p.id AND pc.category = c.category
), CASE WHEN EXISTS (
    SELECT 1 FROM policy_clauses pc
    WHERE pc.rider_policy_id = p.id AND pc.category = c.category
) THEN 'Found in provided demo documents' ELSE 'Not found in provided documents' END
FROM rider_policies p
CROSS JOIN (VALUES
    ('coverage'), ('exclusions'), ('coverage_limits'), ('sub_limits'), ('eligibility'),
    ('waiting_periods'), ('claim_conditions'), ('required_documents'), ('definitions')
) AS c(category)
WHERE p.id IN (
    '30000000-0000-4000-8000-000000000001',
    '30000000-0000-4000-8000-000000000002',
    '30000000-0000-4000-8000-000000000003'
)
ON CONFLICT (rider_policy_id, category) DO NOTHING;

INSERT INTO policy_summaries
    (id, rider_policy_id, summary_text, important_coverage, important_exclusions, important_conditions, model_provider, model_name)
VALUES
    ('70000000-0000-4000-8000-000000000001', '30000000-0000-4000-8000-000000000001',
     'Demo-only summary: potential accidental injury cover during eligible delivery shifts, subject to the schedule limit and claim conditions. Several categories were not found in the sample pages; verify the full policy.',
     '["Accidental injury during eligible delivery shift"]'::jsonb,
     '["Intentional injury", "Incidents involving intoxication"]'::jsonb,
     '["Notify within 48 hours", "Provide incident details and available medical records"]'::jsonb, 'openrouter', 'demo-model'),
    ('70000000-0000-4000-8000-000000000002', '30000000-0000-4000-8000-000000000002',
     'Demo-only summary: sample wording mentions active-shift accident assistance and a three-day waiting period for the disruption benefit. The uploaded sample is incomplete.',
     '["Accident assistance for eligible active shifts"]'::jsonb,
     '[]'::jsonb,
     '["Three-day waiting period for disruption benefit"]'::jsonb, 'openrouter', 'demo-model'),
    ('70000000-0000-4000-8000-000000000003', '30000000-0000-4000-8000-000000000003',
     'Classification pending: OCR detected a possible policyholder name, but policy terms need confirmation against a clearer document.',
     '[]'::jsonb, '[]'::jsonb, '[]'::jsonb, 'openrouter', 'demo-model')
ON CONFLICT (id) DO NOTHING;

INSERT INTO recommendation_runs (id, rider_id, behavior_snapshot, inputs_source)
VALUES
    ('80000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001',
     '{"average_shift_hours":8.25,"night_shift_pct":35,"rainy_shift_pct":42,"high_risk_area_shift_pct":18,"observation_days":30}'::jsonb, 'synthetic_demo'),
    ('80000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002',
     '{"average_shift_hours":6.5,"night_shift_pct":10,"rainy_shift_pct":28,"high_risk_area_shift_pct":12,"observation_days":21}'::jsonb, 'synthetic_demo')
ON CONFLICT (id) DO NOTHING;

INSERT INTO policy_recommendations
    (id, recommendation_run_id, product_id, rank, suitability_score, rationale, coverage_gaps_addressed)
VALUES
    ('81000000-0000-4000-8000-000000000001', '80000000-0000-4000-8000-000000000001', '20000000-0000-4000-8000-000000000002', 1, 88.00,
     'Demo ranking: frequent rainy shifts make a weather-triggered income product worth comparing; confirm trigger rules and exclusions.', '["Weather-related income loss"]'::jsonb),
    ('81000000-0000-4000-8000-000000000002', '80000000-0000-4000-8000-000000000001', '20000000-0000-4000-8000-000000000003', 2, 74.00,
     'Demo ranking: long shifts may make roadside support useful; compare service limits and vehicle eligibility.', '["Breakdown support"]'::jsonb),
    ('81000000-0000-4000-8000-000000000003', '80000000-0000-4000-8000-000000000002', '20000000-0000-4000-8000-000000000001', 1, 81.00,
     'Demo ranking: the rider has no classified accident policy on record; compare the stated limits, exclusions, and eligibility.', '["Accident cover"]'::jsonb)
ON CONFLICT (id) DO NOTHING;

INSERT INTO voice_sessions (id, rider_id, purpose, language_code, provider, started_at, ended_at)
VALUES
    ('90000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001', 'claim_intake', 'kn-IN', 'sarvam',
     '2026-11-18 19:05:00+05:30', '2026-11-18 19:08:00+05:30'),
    ('90000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002', 'policy_help', 'hi-IN', 'sarvam',
     '2026-11-19 11:15:00+05:30', '2026-11-19 11:17:00+05:30')
ON CONFLICT (id) DO NOTHING;

INSERT INTO voice_turns (id, voice_session_id, turn_number, speaker, transcript, stt_provider, tts_provider)
VALUES
    ('91000000-0000-4000-8000-000000000001', '90000000-0000-4000-8000-000000000001', 1, 'rider',
     'This is a demo transcript: I slipped during a rainy delivery shift and hurt my wrist.', 'sarvam', NULL),
    ('91000000-0000-4000-8000-000000000002', '90000000-0000-4000-8000-000000000001', 2, 'assistant',
     'I am sorry that happened. I will record the incident and help list information the insurer may ask for.', NULL, 'sarvam'),
    ('91000000-0000-4000-8000-000000000003', '90000000-0000-4000-8000-000000000002', 1, 'rider',
     'Demo transcript: Can you explain what this policy says about a waiting period?', 'sarvam', NULL)
ON CONFLICT (id) DO NOTHING;

INSERT INTO claims
    (id, rider_id, voice_session_id, incident_type, status, source_channel, rider_description, incident_summary,
     incident_at, reported_at, incident_location, latitude, longitude, estimated_income_loss_inr, structured_profile, logged_at)
VALUES
    ('a0000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001', '90000000-0000-4000-8000-000000000001',
     'accident', 'logged', 'voice',
     'SYNTHETIC DEMO: Rider reports slipping during a rainy delivery shift and sustaining a wrist injury.',
     'Demo incident; medical diagnosis and insurer eligibility have not been verified.',
     '2026-11-18 18:40:00+05:30', '2026-11-18 19:05:00+05:30', 'Near Indiranagar, Bengaluru', 12.978400, 77.640800, 850.00,
     '{"incident_type":"accident","weather":"rain","injury_reported":"wrist","medical_care_received":false,"verification_required":["incident time","shift eligibility","medical records"]}'::jsonb,
     '2026-11-18 19:08:00+05:30'),
    ('a0000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002', NULL,
     'severe_weather', 'evidence_needed', 'text',
     'SYNTHETIC DEMO: Rider says heavy rain disrupted deliveries and reduced earnings during an evening shift.',
     'Demo income disruption report; check whether a weather trigger and eligible shift are documented.',
     '2026-11-20 17:00:00+05:30', '2026-11-20 20:15:00+05:30', 'Near Koramangala, Bengaluru', 12.935200, 77.624500, 600.00,
     '{"incident_type":"severe_weather","reported_weather":"heavy rain","verification_required":["weather source","active shift record","trigger threshold"]}'::jsonb,
     NULL)
ON CONFLICT (id) DO NOTHING;

INSERT INTO claim_evidence
    (id, claim_id, evidence_type, original_filename, storage_key, description, verification_status)
VALUES
    ('b0000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000001', 'photo', 'demo_wrist_photo.jpg',
     'demo/claims/arjun/wrist_photo.jpg', 'Synthetic placeholder; no actual medical image is included.', 'pending'),
    ('b0000000-0000-4000-8000-000000000002', 'a0000000-0000-4000-8000-000000000001', 'platform_shift_log', 'demo_shift_log.json',
     'demo/claims/arjun/shift_log.json', 'Synthetic placeholder for verifying active delivery shift.', 'pending'),
    ('b0000000-0000-4000-8000-000000000003', 'a0000000-0000-4000-8000-000000000002', 'weather_record', 'demo_weather_report.json',
     'demo/claims/meera/weather_report.json', 'Synthetic placeholder; real weather data must be sourced and validated.', 'pending')
ON CONFLICT (id) DO NOTHING;

INSERT INTO claim_policy_assessments
    (id, claim_id, rider_policy_id, rank, fit_score, estimated_success_likelihood_pct, is_recommended, assessment, rationale)
VALUES
    ('c0000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000001', '30000000-0000-4000-8000-000000000001', 1, 78.00, 62.00, true,
     '{"coverage_match":"possible","conditions":["Eligible delivery shift must be confirmed","Notify insurer within stated window"],"evidence_completeness":"partial"}'::jsonb,
     'Demo-only: the sample wording mentions accidental injury during eligible shifts; shift eligibility and medical evidence remain unverified.'),
    ('c0000000-0000-4000-8000-000000000002', 'a0000000-0000-4000-8000-000000000002', '30000000-0000-4000-8000-000000000002', 1, 69.00, 48.00, true,
     '{"coverage_match":"uncertain","conditions":["Confirm weather trigger threshold","Confirm eligible shift and waiting period"],"evidence_completeness":"low"}'::jsonb,
     'Demo-only: the uploaded sample mentions a disruption benefit, but trigger terms and supporting weather/shift records are incomplete.')
ON CONFLICT (id) DO NOTHING;

INSERT INTO claim_readiness_reports
    (id, claim_id, recommended_assessment_id, version, estimated_success_likelihood_pct, supporting_factors,
     weakening_factors, potential_rejection_risks, missing_evidence, recommended_actions, report_text, model_provider, model_name)
VALUES
    ('d0000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000001', 'c0000000-0000-4000-8000-000000000001', 1, 62.00,
     '["Sample policy page mentions accidental injury during eligible delivery shifts","Incident was reported in a voice session"]'::jsonb,
     '["No medical record attached","Shift eligibility not verified","OCR/extracted sample terms are not a complete policy"]'::jsonb,
     '["Incident may fall outside an eligible shift","Claim notification conditions may not be met"]'::jsonb,
     '["Medical record or consultation note","Platform shift record","Incident photo if available"]'::jsonb,
     '["Confirm the exact incident time and active shift","Upload available medical documentation","Review the complete policy and contact the insurer"]'::jsonb,
     'Demo report only. The sample policy may be relevant, but evidence is incomplete. Verify policy wording and facts with the insurer before relying on this assessment.',
     'openrouter', 'demo-model'),
    ('d0000000-0000-4000-8000-000000000002', 'a0000000-0000-4000-8000-000000000002', 'c0000000-0000-4000-8000-000000000002', 1, 48.00,
     '["Rider reports an income disruption during heavy rain","Sample product includes a disruption benefit"]'::jsonb,
     '["Weather trigger has not been independently verified","No active shift record attached"]'::jsonb,
     '["Weather may not meet the policy trigger","Waiting period or location eligibility may not be satisfied"]'::jsonb,
     '["Verified weather report","Active delivery shift log","Full policy trigger wording"]'::jsonb,
     '["Attach a shift record","Confirm the covered location and threshold","Check the waiting period in the complete policy"]'::jsonb,
     'Demo report only. The reported event may be relevant, but coverage cannot be concluded without verified trigger data and complete terms.',
     'openrouter', 'demo-model')
ON CONFLICT (id) DO NOTHING;

COMMIT;
