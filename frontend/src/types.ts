export type DocumentState =
  | "uploaded"
  | "extracting"
  | "extracted"
  | "classified"
  | "failed";

export type CategoryKey =
  | "coverage"
  | "exclusions"
  | "coverage_limits"
  | "sub_limits"
  | "eligibility"
  | "waiting_periods"
  | "claim_conditions"
  | "required_documents"
  | "definitions";

export interface VoiceLanguage {
  code: string;
  label: string;
  speech_input: boolean;
  translation: boolean;
  speech_output: boolean;
}

export interface VoiceLanguageCatalog {
  languages: VoiceLanguage[];
}

export interface TranslationOut {
  translated_text: string;
  source_language_code: string;
  target_language_code: string;
}

export interface BehaviorVoiceDraftRequest {
  transcript: string;
  language_code: string;
}

export interface BehaviorVoiceDraft {
  observation_days: number | null;
  average_shift_hours: number | null;
  night_shift_pct: number | null;
  rainy_shift_pct: number | null;
  high_risk_area_shift_pct: number | null;
  monthly_bandh_exposure: number | null;
  missing_fields: string[];
}

export interface PolicyListItem {
  policy_id: string;
  policy_number: string;
  insurer_name: string;
  policy_name: string;
  policyholder_name: string;
  status: string;
  start_date: string | null;
  end_date: string | null;
  document_count: number;
  clause_count: number;
  categories_found: number;
  categories_total: number;
  category_coverage: Record<string, boolean>;
  summary_preview: string | null;
}

export interface PolicyList {
  rider_id: string;
  total: number;
  limit: number;
  offset: number;
  items: PolicyListItem[];
}

export interface CategoryStatus {
  category: CategoryKey;
  label: string;
  found_in_documents: boolean;
  status_note: string;
  clause_count: number;
}

export interface Clause {
  clause_id: string;
  category: CategoryKey;
  original_text: string;
  simplified_explanation: string;
  source: {
    document_id: string;
    document_name: string;
    page_number: number;
    extraction_method: string;
    extraction_confidence: number | null;
  };
}

export interface PolicyDetail extends PolicyListItem {
  rider_id: string;
  premium_amount_inr: number | null;
  category_status: CategoryStatus[];
  clauses: Clause[];
  summary: {
    summary_text: string;
    important_coverage: string[];
    important_exclusions: string[];
    important_conditions: string[];
    model_provider: string;
    model_name: string | null;
    generated_at: string;
    disclaimer: string;
  } | null;
  documents: {
    document_id: string;
    document_name: string;
    original_filename: string;
    detected_format: string;
    status: DocumentState;
    uploaded_at: string;
  }[];
  disclaimer: string;
}

export interface DocumentStatus {
  document_id: string;
  rider_id: string;
  policy_id: string | null;
  document_name: string;
  original_filename: string;
  detected_format: string;
  mime_type: string;
  status: DocumentState;
  page_count: number;
  extraction_methods: string[];
  processing_error: string | null;
  processing_attempts: number;
  uploaded_at: string;
  processing_started_at: string | null;
  processing_completed_at: string | null;
}

export interface BehaviorProfile {
  rider_id: string;
  observation_days: number;
  average_shift_hours: number;
  night_shift_pct: number;
  rainy_shift_pct: number;
  high_risk_area_shift_pct: number;
  monthly_bandh_exposure: number;
  profile_source: "rider_reported" | "partner_platform" | "synthetic_demo";
  updated_at?: string;
  data_notice?: string;
}

export interface RecommendationItem {
  rank: number;
  product_id: string;
  product_code: string;
  insurer_name: string;
  product_name: string;
  coverage_type: string;
  description: string;
  monthly_premium_inr: number;
  coverage_limit_inr: number | null;
  waiting_period_days: number;
  eligible_conditions: string[];
  exclusions: string[];
  suitability_score: number;
  rationale: string;
  coverage_gaps_addressed: string[];
  claim_rate_evidence: {
    claim_rate_pct: number | null;
    basis: "synthetic_demo" | "verified_insurer_data" | "not_available";
    note: string;
  };
}

export interface RecommendationRun {
  run_id: string;
  rider_id: string;
  generated_at: string;
  inputs_source: string;
  behavior_snapshot: Record<string, unknown>;
  caveats: string[];
  items: RecommendationItem[];
}

export type IncidentType =
  | "accident"
  | "hospitalization"
  | "bandh"
  | "severe_weather"
  | "breakdown"
  | "other";

export type EvidenceType =
  | "photo"
  | "medical_bill"
  | "fir"
  | "platform_shift_log"
  | "weather_record"
  | "repair_receipt"
  | "other";

export type ClaimStatus =
  | "draft"
  | "intake"
  | "evidence_needed"
  | "ready_for_review"
  | "logged"
  | "closed";

export type AssessmentStatus =
  | "not_started"
  | "pending"
  | "running"
  | "succeeded"
  | "failed"
  | "stale";

export type DecimalValue = number | string;

export interface ClaimProfile {
  incident_type: IncidentType;
  incident_summary: string;
  incident_at: string | null;
  incident_location: string | null;
  latitude: DecimalValue | null;
  longitude: DecimalValue | null;
  estimated_income_loss_inr: DecimalValue | null;
  injury_or_damage: string[];
  involved_parties: string[];
  work_context: string | null;
  evidence_available: string[];
  missing_details: string[];
  follow_up_questions: string[];
}

export interface ClaimIntakeRequest {
  description: string;
  source_channel: "text" | "voice" | "mixed";
  language_code: string;
}

export interface ClaimIntake {
  claim_id: string;
  rider_id: string;
  status: ClaimStatus;
  source_channel: "text" | "voice" | "mixed";
  voice_session_id: string | null;
  profile: ClaimProfile;
  duplicate: boolean;
  disclaimer: string;
}

export interface ClaimCorrection {
  incident_type?: IncidentType | null;
  incident_summary?: string | null;
  incident_at?: string | null;
  incident_location?: string | null;
  latitude?: DecimalValue | null;
  longitude?: DecimalValue | null;
  estimated_income_loss_inr?: DecimalValue | null;
  injury_or_damage?: string[] | null;
  involved_parties?: string[] | null;
  work_context?: string | null;
  evidence_available?: string[] | null;
}

export interface ClaimEvidence {
  evidence_id: string;
  evidence_type: EvidenceType;
  original_filename: string;
  description: string | null;
  verification_status: "pending" | "accepted" | "needs_review" | "rejected";
  uploaded_at: string;
}

export interface EvidenceChecklistItem {
  evidence_type: EvidenceType;
  status: "missing" | "not_provided" | "provided" | "not_required" | "unknown";
  required: boolean;
  rationale: string;
  source_clause_id: string | null;
}

export interface ClaimDetail {
  claim_id: string;
  rider_id: string;
  incident_type: IncidentType;
  status: ClaimStatus;
  source_channel: "text" | "voice" | "mixed";
  rider_description: string;
  incident_summary: string | null;
  incident_at: string | null;
  incident_location: string | null;
  latitude: DecimalValue | null;
  longitude: DecimalValue | null;
  estimated_income_loss_inr: DecimalValue | null;
  profile: ClaimProfile;
  evidence: ClaimEvidence[];
  reported_at: string;
  logged_at: string | null;
  assessment_status: AssessmentStatus;
}

export interface EvidenceUpload {
  evidence: ClaimEvidence;
  duplicate: boolean;
  checklist: EvidenceChecklistItem[];
}

export interface ClauseCitation {
  clause_id: string;
  category: string;
  excerpt: string;
  document_id: string;
  document_name: string;
  page_number: number;
  extraction_method: string | null;
  extraction_confidence: DecimalValue | null;
}

export interface ClaimPolicyAssessment {
  assessment_id: string;
  policy_id: string;
  rank: number;
  version: number;
  fit_score: DecimalValue;
  fit_score_label: string;
  outcome: "potential_match" | "uncertain" | "unlikely";
  is_recommended: boolean;
  rationale: string;
  supporting_factors: string[];
  weakening_factors: string[];
  citations: ClauseCitation[];
  disclaimer: string;
}

export interface ClaimReadinessReport {
  report_id: string;
  version: number;
  readiness_band:
    | "needs_information"
    | "potentially_ready_for_review"
    | "no_matching_policy";
  supporting_factors: string[];
  weakening_factors: string[];
  potential_rejection_risks: string[];
  missing_evidence: EvidenceChecklistItem[];
  recommended_actions: string[];
  assessments: ClaimPolicyAssessment[];
  report_text: string;
  created_at: string;
  disclaimer: string;
}

export interface ClaimAssessmentStatus {
  claim_id: string;
  assessment_status: AssessmentStatus;
  job_id: string | null;
  report: ClaimReadinessReport | null;
}

export interface ClaimLog {
  claim_id: string;
  status: "logged";
  logged_at: string;
  report_version: number | null;
  selected_policy_rationale: string | null;
  caveats: string[];
  disclaimer: string;
}

export interface ApiProblem {
  error?: {
    code?: string;
    message?: string;
    request_id?: string;
    details?: unknown;
  };
}
