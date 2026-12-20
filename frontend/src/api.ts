import type {
  ApiProblem,
  ClaimAssessmentStatus,
  ClaimCorrection,
  ClaimDetail,
  ClaimIntake,
  ClaimIntakeRequest,
  ClaimLog,
  BehaviorProfile,
  BehaviorVoiceDraft,
  BehaviorVoiceDraftRequest,
  DocumentStatus,
  EvidenceType,
  EvidenceUpload,
  PolicyDetail,
  PolicyList,
  RecommendationRun,
  TranslationOut,
  VoiceLanguageCatalog,
} from "./types";

const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(
  /\/$/,
  "",
);
const API_ROOT = `${API_ORIGIN}/api/v1`;
export const RIDER_ID =
  import.meta.env.VITE_RIDER_ID ?? "10000000-0000-4000-8000-000000000001";

export class ApiError extends Error {
  code: string;
  requestId?: string;
  status: number;

  constructor(message: string, status: number, code = "request_failed", requestId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_ROOT}${path}`, {
      ...init,
      headers: {
        "X-Rider-Id": RIDER_ID,
        ...(init.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
        ...init.headers,
      },
    });
  } catch {
    throw new ApiError(
      `Could not reach Assura API at ${API_ORIGIN}. Check that the backend is running.`,
      0,
      "api_unavailable",
    );
  }

  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ApiProblem;
    throw new ApiError(
      body.error?.message ?? `Request failed (${response.status}).`,
      response.status,
      body.error?.code,
      body.error?.request_id,
    );
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  listPolicies: (offset = 0) =>
    request<PolicyList>(`/riders/${RIDER_ID}/policies?limit=50&offset=${offset}`),
  policy: (policyId: string) => request<PolicyDetail>(`/policies/${policyId}`),
  document: (documentId: string) => request<DocumentStatus>(`/policies/documents/${documentId}`),
  uploadPolicy: (file: File, documentName: string) => {
    const body = new FormData();
    body.set("rider_id", RIDER_ID);
    body.set("document_name", documentName);
    body.set("file", file);
    return request<{ document_id: string; policy_id: string | null; duplicate: boolean }>(
      "/policies/documents",
      { method: "POST", body },
    );
  },
  retryDocument: (documentId: string) =>
    request<{ document_id: string; status: string }>(
      `/policies/documents/${documentId}/retry`,
      { method: "POST" },
    ),
  behavior: () => request<BehaviorProfile>(`/riders/${RIDER_ID}/behavior`),
  voiceLanguages: () => request<VoiceLanguageCatalog>("/voice/languages"),
  translate: (text: string, sourceLanguageCode: string, targetLanguageCode: string) =>
    request<TranslationOut>("/voice/translations", {
      method: "POST",
      body: JSON.stringify({
        text,
        source_language_code: sourceLanguageCode,
        target_language_code: targetLanguageCode,
      }),
    }),
  extractBehaviorDraft: (transcript: string, languageCode: string) =>
    request<BehaviorVoiceDraft>(`/riders/${RIDER_ID}/behavior-drafts`, {
      method: "POST",
      body: JSON.stringify({
        transcript,
        language_code: languageCode,
      } satisfies BehaviorVoiceDraftRequest),
    }),
  saveBehavior: (profile: Omit<BehaviorProfile, "rider_id" | "updated_at" | "data_notice">) =>
    request<BehaviorProfile>(`/riders/${RIDER_ID}/behavior`, {
      method: "PUT",
      body: JSON.stringify(profile),
    }),
  recommend: (limit = 5) =>
    request<RecommendationRun>("/recommendations", {
      method: "POST",
      body: JSON.stringify({ limit }),
    }),
  recommendation: (runId: string) => request<RecommendationRun>(`/recommendations/${runId}`),
  transcribe: async (file: File, language: string) => {
    const body = new FormData();
    body.set("language", language);
    body.set("file", file);
    return request<{ text: string; language_code: string; confidence: number | null; provider: string }>(
      "/voice/transcriptions",
      { method: "POST", body },
    );
  },
  claimIntake: (payload: ClaimIntakeRequest, idempotencyKey: string) =>
    request<ClaimIntake>("/claims/intake", {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    }),
  voiceClaimIntake: (file: File, languageCode: string, idempotencyKey: string) => {
    const body = new FormData();
    body.set("language_code", languageCode);
    body.set("file", file);
    return request<ClaimIntake>("/claims/intake/voice", {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body,
    });
  },
  claim: (claimId: string) =>
    request<ClaimDetail>(`/claims/${encodeURIComponent(claimId)}`),
  correctClaim: (claimId: string, correction: ClaimCorrection) =>
    request<ClaimDetail>(`/claims/${encodeURIComponent(claimId)}`, {
      method: "PATCH",
      body: JSON.stringify(correction),
    }),
  uploadClaimEvidence: (
    claimId: string,
    evidenceType: EvidenceType,
    file: File,
    description?: string,
  ) => {
    const body = new FormData();
    body.set("evidence_type", evidenceType);
    body.set("file", file);
    if (description?.trim()) body.set("description", description.trim());
    return request<EvidenceUpload>(`/claims/${encodeURIComponent(claimId)}/evidence`, {
      method: "POST",
      body,
    });
  },
  assessClaim: (claimId: string) =>
    request<ClaimAssessmentStatus>(`/claims/${encodeURIComponent(claimId)}/assess`, {
      method: "POST",
    }),
  claimReadiness: (claimId: string) =>
    request<ClaimAssessmentStatus>(`/claims/${encodeURIComponent(claimId)}/readiness`),
  logClaim: (claimId: string) =>
    request<ClaimLog>(`/claims/${encodeURIComponent(claimId)}/log`, {
      method: "POST",
    }),
  synthesize: async (text: string, languageCode: string) => {
    const response = await fetch(`${API_ROOT}/voice/syntheses`, {
      method: "POST",
      headers: { "X-Rider-Id": RIDER_ID, "Content-Type": "application/json" },
      body: JSON.stringify({ text, language_code: languageCode }),
    }).catch(() => {
      throw new ApiError(`Could not reach Assura API at ${API_ORIGIN}.`, 0, "api_unavailable");
    });
    if (!response.ok) {
      const body = (await response.json().catch(() => ({}))) as ApiProblem;
      throw new ApiError(
        body.error?.message ?? `Voice request failed (${response.status}).`,
        response.status,
        body.error?.code,
        body.error?.request_id,
      );
    }
    return URL.createObjectURL(await response.blob());
  },
  live: async () => {
    const response = await fetch(`${API_ORIGIN}/health/live`);
    if (!response.ok) throw new ApiError("Assura API is not ready.", response.status);
    return (await response.json()) as { status: string };
  },
  ready: async () => {
    const response = await fetch(`${API_ORIGIN}/health/ready`);
    if (!response.ok) throw new ApiError("Assura API is not ready.", response.status);
    return (await response.json()) as { status: string; components?: Record<string, string> };
  },
};

export function apiOrigin() {
  return API_ORIGIN;
}
