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

export interface ApiProblem {
  error?: {
    code?: string;
    message?: string;
    request_id?: string;
    details?: unknown;
  };
}

\n