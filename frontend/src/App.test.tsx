import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { api, ApiError, RIDER_ID } from "./api";
import { DEMO_BEHAVIOR, DEMO_DETAIL, DEMO_POLICIES } from "./demo";
import type {
  ClaimAssessmentStatus,
  ClaimDetail,
  ClaimIntake,
  DocumentStatus,
  EvidenceChecklistItem,
  EvidenceUpload,
  RecommendationRun,
} from "./types";

const profile = {
  incident_type: "accident" as const,
  incident_summary: "Slipped during a delivery shift.",
  incident_at: null,
  incident_location: null,
  latitude: null,
  longitude: null,
  estimated_income_loss_inr: null,
  injury_or_damage: ["wrist pain"],
  involved_parties: [],
  work_context: "On an active delivery",
  evidence_available: [],
  missing_details: ["incident date"],
  follow_up_questions: ["When did the incident happen?"],
};

const intakeResult: ClaimIntake = {
  claim_id: "claim-123",
  rider_id: RIDER_ID,
  status: "intake",
  source_channel: "text",
  voice_session_id: null,
  profile,
  duplicate: false,
  disclaimer: "Preparation only.",
};

const claimDetail: ClaimDetail = {
  claim_id: intakeResult.claim_id,
  rider_id: RIDER_ID,
  incident_type: "accident",
  status: "intake",
  source_channel: "text",
  rider_description: "I slipped during a delivery shift and hurt my wrist.",
  incident_summary: profile.incident_summary,
  incident_at: null,
  incident_location: null,
  latitude: null,
  longitude: null,
  estimated_income_loss_inr: null,
  profile,
  evidence: [],
  reported_at: "2026-03-03T08:00:00Z",
  logged_at: null,
  assessment_status: "not_started",
};

const failedDocumentStatus: DocumentStatus = {
  document_id: "document-1",
  rider_id: RIDER_ID,
  policy_id: null,
  document_name: "Rider accident policy",
  original_filename: "policy.pdf",
  detected_format: "pdf",
  mime_type: "application/pdf",
  status: "failed",
  page_count: 0,
  extraction_methods: [],
  processing_error: "Document processing is unavailable.",
  processing_attempts: 1,
  uploaded_at: "2026-03-03T08:00:00Z",
  processing_started_at: null,
  processing_completed_at: null,
};

const classifiedDocumentStatus: DocumentStatus = {
  ...failedDocumentStatus,
  policy_id: DEMO_DETAIL.policy_id,
  status: "classified",
  page_count: 4,
  extraction_methods: ["native_text"],
  processing_error: null,
  processing_attempts: 2,
  processing_completed_at: "2026-03-03T08:05:00Z",
};

const checklist: EvidenceChecklistItem[] = [
  {
    evidence_type: "medical_bill",
    status: "provided",
    required: true,
    rationale: "A bill was attached for review.",
    source_clause_id: "clause-1",
  },
  {
    evidence_type: "fir",
    status: "not_provided",
    required: false,
    rationale: "No FIR has been supplied.",
    source_clause_id: null,
  },
  {
    evidence_type: "photo",
    status: "unknown",
    required: false,
    rationale: "The policy context is incomplete.",
    source_clause_id: null,
  },
  {
    evidence_type: "repair_receipt",
    status: "missing",
    required: true,
    rationale: "A receipt has not been supplied.",
    source_clause_id: null,
  },
  {
    evidence_type: "weather_record",
    status: "not_required",
    required: false,
    rationale: "This item is not needed for this incident.",
    source_clause_id: null,
  },
];

const report: NonNullable<ClaimAssessmentStatus["report"]> = {
  report_id: "report-1",
  version: 1,
  readiness_band: "potentially_ready_for_review",
  supporting_factors: ["Incident occurred during a reported shift."],
  weakening_factors: [],
  potential_rejection_risks: ["Incident date is not confirmed."],
  missing_evidence: checklist,
  recommended_actions: ["Confirm the incident date."],
  assessments: [
    {
      assessment_id: "assessment-1",
      policy_id: DEMO_DETAIL.policy_id,
      rank: 1,
      version: 1,
      fit_score: "72",
      fit_score_label: "Relative policy-fit index; not an approval likelihood.",
      outcome: "potential_match",
      is_recommended: true,
      rationale: "Some supplied clauses appear relevant.",
      supporting_factors: ["Accident language is present."],
      weakening_factors: [],
      citations: [
        {
          clause_id: "clause-1",
          category: "coverage",
          excerpt: "Cover may apply during an eligible shift.",
          document_id: "document-1",
          document_name: "Rider cover policy",
          page_number: 4,
          extraction_method: "native_text",
          extraction_confidence: "0.92",
        },
      ],
      disclaimer: "Preparation only.",
    },
  ],
  report_text: "The incident may fit parts of the supplied policy.",
  created_at: "2026-03-03T09:00:00Z",
  disclaimer: "This is not an insurer decision or guarantee.",
};

const recommendationRun: RecommendationRun = {
  run_id: "run-1",
  rider_id: RIDER_ID,
  generated_at: "2026-03-03T10:00:00Z",
  inputs_source: "rider_reported",
  behavior_snapshot: {},
  caveats: [],
  items: [
    {
      rank: 1,
      product_id: "product-1",
      product_code: "DEMO-ACC-1",
      insurer_name: "Sample Insurer",
      product_name: "Shift accident cover",
      coverage_type: "personal_accident",
      description: "A synthetic demo catalogue item.",
      monthly_premium_inr: 99,
      coverage_limit_inr: 100_000,
      waiting_period_days: 0,
      eligible_conditions: [],
      exclusions: [],
      suitability_score: 82,
      rationale: "It addresses a reported accident-related gap.",
      coverage_gaps_addressed: [],
      claim_rate_evidence: {
        claim_rate_pct: null,
        basis: "not_available",
        note: "No verified claim-rate data is available.",
      },
    },
  ],
};

function setCommonApiResponses() {
  vi.spyOn(api, "ready").mockResolvedValue({ status: "ok" });
  vi.spyOn(api, "listPolicies").mockResolvedValue({
    rider_id: RIDER_ID,
    total: 1,
    limit: 50,
    offset: 0,
    items: [DEMO_POLICIES[0]],
  });
  vi.spyOn(api, "behavior").mockResolvedValue(DEMO_BEHAVIOR);
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Assura frontend workflows", () => {
  it("loads a live policy register and opens its cited policy detail", async () => {
    const user = userEvent.setup();
    setCommonApiResponses();
    const policySpy = vi.spyOn(api, "policy").mockResolvedValue(DEMO_DETAIL);
    render(<App />);

    const policyNavigation = within(screen.getByRole("navigation", { name: "Policy tools" }));
    await user.click(policyNavigation.getByRole("button", { name: /My policies/ }));
    expect(await screen.findByRole("heading", { name: "Policy register" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Rider Accident Basic/ })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Rider Accident Basic/ }));

    expect(await screen.findByRole("heading", { name: "Rider Accident Basic" })).toBeInTheDocument();
    expect(policySpy).toHaveBeenCalledWith(DEMO_DETAIL.policy_id);
    expect(screen.getByRole("heading", { name: "Original words, clearly cited" })).toBeInTheDocument();
  });

  it("saves a behaviour profile and generates Component 1 recommendations", async () => {
    const user = userEvent.setup();
    setCommonApiResponses();
    const saveSpy = vi.spyOn(api, "saveBehavior").mockResolvedValue(DEMO_BEHAVIOR);
    const recommendSpy = vi.spyOn(api, "recommend").mockResolvedValue(recommendationRun);
    render(<App />);

    await user.click(
      within(screen.getByRole("navigation", { name: "Policy tools" })).getByRole("button", {
        name: "Cover options",
      }),
    );
    await screen.findByRole("heading", { name: "Cover options" });
    await user.clear(screen.getByRole("spinbutton", { name: /Observation window/ }));
    await user.type(screen.getByRole("spinbutton", { name: /Observation window/ }), "90");
    await user.click(screen.getByRole("button", { name: "Save profile" }));
    await screen.findByText("Behaviour profile saved.");

    await user.click(screen.getByRole("button", { name: "Compare options" }));

    expect(await screen.findByRole("heading", { name: "Shift accident cover" })).toBeInTheDocument();
    expect(saveSpy).toHaveBeenCalled();
    expect(recommendSpy).toHaveBeenCalledWith(5);
    expect(screen.getByText(/not insurer terms or approval predictions/)).toBeInTheDocument();
  });

  it("uploads a policy, retries a failed document, and opens its classified record", async () => {
    const user = userEvent.setup();
    setCommonApiResponses();
    const file = new File(["policy"], "policy.pdf", { type: "application/pdf" });
    const uploadSpy = vi.spyOn(api, "uploadPolicy").mockResolvedValue({
      document_id: "document-1",
      policy_id: null,
      duplicate: false,
    });
    const documentSpy = vi
      .spyOn(api, "document")
      .mockResolvedValueOnce(failedDocumentStatus)
      .mockResolvedValueOnce(classifiedDocumentStatus);
    const retrySpy = vi.spyOn(api, "retryDocument").mockResolvedValue({
      document_id: "document-1",
      status: "uploaded",
    });
    const policySpy = vi.spyOn(api, "policy").mockResolvedValue(DEMO_DETAIL);
    render(<App />);

    await user.click(
      within(screen.getByRole("navigation", { name: "Policy tools" })).getByRole("button", {
        name: /My policies/,
      }),
    );
    await user.click(screen.getByRole("button", { name: "Add policy" }));
    await user.type(screen.getByRole("textbox", { name: /File label/ }), "Rider accident policy");
    await user.upload(screen.getByLabelText("Choose a policy document file"), file);
    await user.click(screen.getByRole("button", { name: "Upload document" }));

    expect(await screen.findByRole("heading", { name: "We couldn't finish this file." })).toBeInTheDocument();
    expect(uploadSpy).toHaveBeenCalledWith(file, "Rider accident policy");
    await user.click(screen.getByRole("button", { name: "Retry processing" }));

    expect(retrySpy).toHaveBeenCalledWith("document-1");
    expect(
      await screen.findByRole("heading", { name: "Your document is ready." }, { timeout: 4_000 }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Open policy detail/ }));

    expect(await screen.findByRole("heading", { name: "Rider Accident Basic" })).toBeInTheDocument();
    expect(policySpy).toHaveBeenCalledWith(DEMO_DETAIL.policy_id);
    expect(documentSpy).toHaveBeenCalledTimes(2);
  });

  it("uses direct voice claim intake with the selected audio and language", async () => {
    const user = userEvent.setup();
    setCommonApiResponses();
    const voiceClaim = { ...intakeResult, source_channel: "voice" as const };
    const voiceClaimSpy = vi.spyOn(api, "voiceClaimIntake").mockResolvedValue(voiceClaim);
    vi.spyOn(api, "claim").mockResolvedValue({ ...claimDetail, source_channel: "voice" });
    render(<App />);
    await user.click(
      within(screen.getByRole("navigation", { name: "Claim preparation" })).getByRole("button", {
        name: "ClaimGuard",
      }),
    );
    const audio = new File(["audio"], "incident.wav", { type: "audio/wav" });
    await user.upload(screen.getByLabelText("Choose an audio file for claim intake"), audio);
    await user.selectOptions(screen.getByRole("combobox", { name: "Voice note language" }), "hi-IN");
    await user.click(screen.getByRole("button", { name: "Create claim from voice" }));

    expect(await screen.findByText(`CLAIM / ${intakeResult.claim_id}`)).toBeInTheDocument();
    expect(voiceClaimSpy).toHaveBeenCalledWith(audio, "hi-IN", expect.any(String));
  });

  it("preserves a voice note and idempotency key after a provider failure", async () => {
    const user = userEvent.setup();
    setCommonApiResponses();
    const voiceClaimSpy = vi.spyOn(api, "voiceClaimIntake").mockRejectedValue(
      new ApiError("Speech service is temporarily unavailable.", 503, "provider_unavailable", "request-voice"),
    );
    const claimSpy = vi.spyOn(api, "claim");
    render(<App />);
    await user.click(
      within(screen.getByRole("navigation", { name: "Claim preparation" })).getByRole("button", {
        name: "ClaimGuard",
      }),
    );
    const audio = new File(["audio"], "incident.wav", { type: "audio/wav" });
    const fileInput = screen.getByLabelText("Choose an audio file for claim intake") as HTMLInputElement;
    await user.upload(fileInput, audio);
    await user.click(screen.getByRole("button", { name: "Create claim from voice" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A voice or assessment provider is unavailable or has reached its quota.",
    );
    expect(fileInput.files?.[0]).toBe(audio);
    expect(screen.queryByText(`CLAIM / ${intakeResult.claim_id}`)).not.toBeInTheDocument();
    expect(claimSpy).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Create claim from voice" }));
    await waitFor(() => expect(voiceClaimSpy).toHaveBeenCalledTimes(2));
    expect(voiceClaimSpy.mock.calls[1][2]).toBe(voiceClaimSpy.mock.calls[0][2]);
  });

  it("shows and clears inline text validation without sending an invalid intake", async () => {
    const user = userEvent.setup();
    setCommonApiResponses();
    const intakeSpy = vi.spyOn(api, "claimIntake");
    render(<App />);
    await user.click(
      within(screen.getByRole("navigation", { name: "Claim preparation" })).getByRole("button", {
        name: "ClaimGuard",
      }),
    );
    const description = screen.getByRole("textbox", { name: "Incident description" });
    await user.type(description, "a");
    await user.click(screen.getByRole("button", { name: "Create claim record" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Describe what happened in at least three characters.",
    );
    expect(description).toHaveAttribute("aria-invalid", "true");
    expect(description).toHaveFocus();
    expect(intakeSpy).not.toHaveBeenCalled();

    await user.type(description, "bc");
    expect(screen.queryByText("Describe what happened in at least three characters.")).not.toBeInTheDocument();
    expect(description).not.toHaveAttribute("aria-invalid", "true");
  });

  it("creates a text claim, uploads evidence, polls a cited report, then logs locally", async () => {
    const user = userEvent.setup();
    setCommonApiResponses();
    const claimSpy = vi.spyOn(api, "claimIntake").mockResolvedValue(intakeResult);
    vi.spyOn(api, "claim")
      .mockResolvedValueOnce(claimDetail)
      .mockResolvedValueOnce({
        ...claimDetail,
        evidence: [
          {
            evidence_id: "evidence-1",
            evidence_type: "medical_bill",
            original_filename: "bill.pdf",
            description: "Hospital bill",
            verification_status: "pending",
            uploaded_at: "2026-03-03T08:30:00Z",
          },
        ],
      })
      .mockResolvedValueOnce({
        ...claimDetail,
        status: "logged",
        logged_at: "2026-03-03T09:10:00Z",
      });
    const uploadSpy = vi.spyOn(api, "uploadClaimEvidence").mockResolvedValue({
      duplicate: false,
      evidence: {
        evidence_id: "evidence-1",
        evidence_type: "medical_bill",
        original_filename: "bill.pdf",
        description: "Hospital bill",
        verification_status: "pending",
        uploaded_at: "2026-03-03T08:30:00Z",
      },
      checklist,
    } satisfies EvidenceUpload);
    vi.spyOn(api, "claimReadiness")
      .mockResolvedValueOnce({
        claim_id: intakeResult.claim_id,
        assessment_status: "not_started",
        job_id: null,
        report: null,
      })
      .mockResolvedValueOnce({
        claim_id: intakeResult.claim_id,
        assessment_status: "succeeded",
        job_id: null,
        report,
      });
    vi.spyOn(api, "assessClaim").mockResolvedValue({
      claim_id: intakeResult.claim_id,
      assessment_status: "pending",
      job_id: "job-1",
      report: null,
    });
    const correctSpy = vi.spyOn(api, "correctClaim").mockResolvedValue({
      ...claimDetail,
      profile: { ...profile, incident_summary: "Updated incident summary." },
      incident_summary: "Updated incident summary.",
      assessment_status: "stale",
    });
    const logSpy = vi.spyOn(api, "logClaim").mockResolvedValue({
      claim_id: intakeResult.claim_id,
      status: "logged",
      logged_at: "2026-03-03T09:10:00Z",
      report_version: 1,
      selected_policy_rationale: "Some supplied clauses appear relevant.",
      caveats: ["Confirm all terms in the original policy."],
      disclaimer: "Logged locally only.",
    });

    render(<App />);
    const claimNavigation = within(screen.getByRole("navigation", { name: "Claim preparation" }));
    await user.click(claimNavigation.getByRole("button", { name: "ClaimGuard" }));
    await user.type(
      screen.getByRole("textbox", { name: "Incident description" }),
      "I slipped during a delivery shift and hurt my wrist.",
    );
    await user.click(screen.getByRole("button", { name: "Create claim record" }));

    expect(await screen.findByText(`CLAIM / ${intakeResult.claim_id}`)).toBeInTheDocument();
    expect(screen.getByText("When did the incident happen?")).toBeInTheDocument();
    expect(claimSpy).toHaveBeenCalledWith(
      {
        description: "I slipped during a delivery shift and hurt my wrist.",
        source_channel: "text",
        language_code: "en-IN",
      },
      expect.any(String),
    );

    await user.click(
      within(screen.getByRole("navigation", { name: "Policy tools" })).getByRole("button", {
        name: /My policies/,
      }),
    );
    await user.click(
      within(screen.getByRole("navigation", { name: "Claim preparation" })).getByRole("button", {
        name: "ClaimGuard",
      }),
    );
    expect(screen.getByRole("textbox", { name: "Incident description" })).toHaveValue(
      "I slipped during a delivery shift and hurt my wrist.",
    );
    expect(screen.getByText(`CLAIM / ${intakeResult.claim_id}`)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "02 / EVIDENCE" }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Evidence type" }), "medical_bill");
    await user.upload(
      screen.getByLabelText("Choose an evidence file"),
      new File(["bill"], "bill.pdf", { type: "application/pdf" }),
    );
    await user.type(screen.getByLabelText("Short description (optional)"), "Hospital bill");
    await user.click(screen.getByRole("button", { name: "Upload evidence" }));

    expect(await screen.findByText("not provided")).toBeInTheDocument();
    expect(screen.getByText("unknown")).toBeInTheDocument();
    expect(screen.getByText("missing")).toBeInTheDocument();
    expect(screen.getByText("not required")).toBeInTheDocument();
    expect(screen.getByText("bill.pdf")).toBeInTheDocument();
    expect(screen.getByText("Hospital bill")).toBeInTheDocument();
    expect(screen.getByText("pending")).toBeInTheDocument();
    expect(uploadSpy).toHaveBeenCalledWith(
      intakeResult.claim_id,
      "medical_bill",
      expect.any(File),
      "Hospital bill",
    );

    await user.click(screen.getByRole("button", { name: "03 / READINESS" }));
    const assessButton = await screen.findByRole("button", { name: "Assess readiness" });
    await waitFor(() => expect(assessButton).toBeEnabled());
    await user.click(assessButton);
    expect(await screen.findByText("Assessment is running. This page will update when a report is ready.")).toBeInTheDocument();
    expect(
      await screen.findByRole(
        "heading",
        { name: "Potentially ready for review" },
        { timeout: 4_000 },
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/Cover may apply during an eligible shift/)).toBeInTheDocument();
    expect(screen.getByText(/Relative policy-fit index; not an approval likelihood/)).toBeInTheDocument();
    expect(screen.getByText("This is not an insurer decision or guarantee.")).toBeInTheDocument();

    await user.click(
      within(screen.getByRole("navigation", { name: "Claim preparation" })).getByRole("button", {
        name: "ClaimGuard",
      }),
    );
    await user.clear(screen.getByRole("textbox", { name: "Incident summary" }));
    await user.type(screen.getByRole("textbox", { name: "Incident summary" }), "Updated incident summary.");
    await user.click(screen.getByRole("button", { name: "Save corrections" }));
    await waitFor(() =>
      expect(correctSpy).toHaveBeenCalledWith(
        intakeResult.claim_id,
        { incident_summary: "Updated incident summary." },
      ),
    );
    await user.click(screen.getByRole("button", { name: "03 / READINESS" }));
    expect(await screen.findByText(/previous report below is stale/)).toBeInTheDocument();
    expect(screen.getByText(/READINESS \/ VERSION 1 \/ STALE/)).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: /I understand this only logs a record in Assura/ }));
    await user.click(screen.getByRole("button", { name: "Log claim in Assura" }));

    expect(await screen.findByText(/Logged in Assura on/)).toBeInTheDocument();
    expect(screen.getByText(/No insurer submission was made/)).toBeInTheDocument();
    expect(logSpy).toHaveBeenCalledWith(intakeResult.claim_id);
  });

  it("keeps a failed claim write visibly unpersisted and preserves the rider's text", async () => {
    const user = userEvent.setup();
    setCommonApiResponses();
    const intakeSpy = vi.spyOn(api, "claimIntake").mockRejectedValue(
      new ApiError("Rider consent is required.", 409, "rider_consent_required", "request-2"),
    );
    const claimSpy = vi.spyOn(api, "claim");
    render(<App />);
    await user.click(
      within(screen.getByRole("navigation", { name: "Claim preparation" })).getByRole("button", {
        name: "ClaimGuard",
      }),
    );

    const description = screen.getByRole("textbox", { name: "Incident description" });
    await user.type(description, "I had an incident during a delivery shift.");
    await user.click(screen.getByRole("button", { name: "Create claim record" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Rider consent is required.");
    expect(screen.getByRole("textbox", { name: "Incident description" })).toHaveValue(
      "I had an incident during a delivery shift.",
    );
    expect(screen.queryByText(/Saved to Assura for this rider/)).not.toBeInTheDocument();
    expect(claimSpy).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Create claim record" }));
    await waitFor(() => expect(intakeSpy).toHaveBeenCalledTimes(2));
    expect(intakeSpy.mock.calls[1][1]).toBe(intakeSpy.mock.calls[0][1]);
  });

  it("shows a busy state while intake is in flight", async () => {
    const user = userEvent.setup();
    setCommonApiResponses();
    let resolveIntake: ((value: ClaimIntake) => void) | undefined;
    vi.spyOn(api, "claimIntake").mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveIntake = resolve;
        }),
    );
    vi.spyOn(api, "claim").mockResolvedValue(claimDetail);
    render(<App />);
    await user.click(
      within(screen.getByRole("navigation", { name: "Claim preparation" })).getByRole("button", {
        name: "ClaimGuard",
      }),
    );
    await user.type(
      screen.getByRole("textbox", { name: "Incident description" }),
      "I had an incident during a delivery shift.",
    );
    await user.click(screen.getByRole("button", { name: "Create claim record" }));

    expect(screen.getByRole("button", { name: "Saving incident..." })).toBeDisabled();
    resolveIntake?.(intakeResult);
    await waitFor(() =>
      expect(screen.getByText(`CLAIM / ${intakeResult.claim_id}`)).toBeInTheDocument(),
    );
  });
});
