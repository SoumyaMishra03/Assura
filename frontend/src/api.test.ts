import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, RIDER_ID } from "./api";

const jsonResponse = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

describe("frontend API client", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends rider scope and idempotency key for text claim intake", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ claim_id: "claim-1", duplicate: false }),
    );
    const payload = {
      description: "I had an accident during a delivery shift.",
      source_channel: "text" as const,
      language_code: "en-IN",
    };

    await api.claimIntake(payload, "intent-1");

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain("/api/v1/claims/intake");
    expect(new Headers(init.headers).get("X-Rider-Id")).toBe(RIDER_ID);
    expect(new Headers(init.headers).get("Idempotency-Key")).toBe("intent-1");
    expect(JSON.parse(init.body as string)).toEqual(payload);
  });

  it("uses multipart form data for direct claim voice intake", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ claim_id: "claim-voice", duplicate: false }, 201),
    );
    const audio = new File(["audio"], "incident.wav", { type: "audio/wav" });

    await api.voiceClaimIntake(audio, "hi-IN", "voice-intent-1");

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const body = init.body as FormData;
    expect(url).toContain("/api/v1/claims/intake/voice");
    expect(new Headers(init.headers).get("Idempotency-Key")).toBe("voice-intent-1");
    expect(new Headers(init.headers).has("Content-Type")).toBe(false);
    expect(body.get("language_code")).toBe("hi-IN");
    expect(body.get("file")).toBe(audio);
  });

  it("loads the shared voice language catalog with rider scope", async () => {
    const catalog = {
      languages: [
        {
          code: "en-IN",
          label: "English (India)",
          speech_input: true,
          translation: true,
          speech_output: true,
        },
      ],
    };
    fetchMock.mockResolvedValueOnce(jsonResponse(catalog));

    await expect(api.voiceLanguages()).resolves.toEqual(catalog);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain("/api/v1/voice/languages");
    expect(new Headers(init.headers).get("X-Rider-Id")).toBe(RIDER_ID);
  });

  it("translates selected text through the shared voice endpoint", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        translated_text: "नमस्ते",
        source_language_code: "en-IN",
        target_language_code: "hi-IN",
      }),
    );

    await expect(api.translate("Hello", "en-IN", "hi-IN")).resolves.toEqual({
      translated_text: "नमस्ते",
      source_language_code: "en-IN",
      target_language_code: "hi-IN",
    });

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain("/api/v1/voice/translations");
    expect(new Headers(init.headers).get("X-Rider-Id")).toBe(RIDER_ID);
    expect(JSON.parse(init.body as string)).toEqual({
      text: "Hello",
      source_language_code: "en-IN",
      target_language_code: "hi-IN",
    });
  });

  it("extracts a non-persistent behavior draft with rider scope", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        observation_days: 30,
        average_shift_hours: 8,
        night_shift_pct: null,
        rainy_shift_pct: 20,
        high_risk_area_shift_pct: null,
        monthly_bandh_exposure: 2,
        missing_fields: ["night_shift_pct", "high_risk_area_shift_pct"],
      }),
    );

    await expect(
      api.extractBehaviorDraft("मैं रोज़ आठ घंटे काम करता हूँ।", "hi-IN"),
    ).resolves.toMatchObject({
      observation_days: 30,
      missing_fields: ["night_shift_pct", "high_risk_area_shift_pct"],
    });

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain(`/api/v1/riders/${RIDER_ID}/behavior-drafts`);
    expect(new Headers(init.headers).get("X-Rider-Id")).toBe(RIDER_ID);
    expect(JSON.parse(init.body as string)).toEqual({
      transcript: "मैं रोज़ आठ घंटे काम करता हूँ।",
      language_code: "hi-IN",
    });
  });

  it("uploads evidence with the backend's multipart field names", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ duplicate: false, checklist: [], evidence: {} }, 201),
    );
    const file = new File(["receipt"], "medical.txt", { type: "text/plain" });

    await api.uploadClaimEvidence("claim/1", "medical_bill", file, "Hospital receipt");

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const body = init.body as FormData;
    expect(url).toContain("/api/v1/claims/claim%2F1/evidence");
    expect(body.get("evidence_type")).toBe("medical_bill");
    expect(body.get("file")).toBe(file);
    expect(body.get("description")).toBe("Hospital receipt");
  });

  it("keeps policy upload, document status, retry, and rider scope contracts", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ document_id: "document-1" }, 202))
      .mockResolvedValueOnce(jsonResponse({ document_id: "document-1", status: "failed" }))
      .mockResolvedValueOnce(jsonResponse({ document_id: "document-1", status: "uploaded" }, 202));
    const file = new File(["policy"], "policy.pdf", { type: "application/pdf" });

    await api.uploadPolicy(file, "Rider policy");
    await api.document("document-1");
    await api.retryDocument("document-1");

    const [uploadUrl, uploadInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    const uploadBody = uploadInit.body as FormData;
    expect(uploadUrl).toContain("/api/v1/policies/documents");
    expect(new Headers(uploadInit.headers).get("X-Rider-Id")).toBe(RIDER_ID);
    expect(new Headers(uploadInit.headers).has("Content-Type")).toBe(false);
    expect(uploadBody.get("rider_id")).toBe(RIDER_ID);
    expect(uploadBody.get("document_name")).toBe("Rider policy");
    expect(uploadBody.get("file")).toBe(file);
    expect(fetchMock.mock.calls[1][0]).toContain("/api/v1/policies/documents/document-1");
    expect(fetchMock.mock.calls[2][0]).toContain("/api/v1/policies/documents/document-1/retry");
  });

  it("uses existing behaviour and recommendation methods and paths", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ rider_id: RIDER_ID }))
      .mockResolvedValueOnce(jsonResponse({ rider_id: RIDER_ID }))
      .mockResolvedValueOnce(jsonResponse({ run_id: "run-1" }, 201))
      .mockResolvedValueOnce(jsonResponse({ run_id: "run-1" }));
    const behavior = {
      observation_days: 30,
      average_shift_hours: 8,
      night_shift_pct: 10,
      rainy_shift_pct: 20,
      high_risk_area_shift_pct: 15,
      monthly_bandh_exposure: 1,
      profile_source: "rider_reported" as const,
    };

    await api.behavior();
    await api.saveBehavior(behavior);
    await api.recommend(5);
    await api.recommendation("run-1");

    expect(fetchMock.mock.calls[0][0]).toContain(`/api/v1/riders/${RIDER_ID}/behavior`);
    expect(fetchMock.mock.calls[1][0]).toContain(`/api/v1/riders/${RIDER_ID}/behavior`);
    expect((fetchMock.mock.calls[1][1] as RequestInit).method).toBe("PUT");
    expect(JSON.parse((fetchMock.mock.calls[1][1] as RequestInit).body as string)).toEqual(behavior);
    expect(fetchMock.mock.calls[2][0]).toContain("/api/v1/recommendations");
    expect(JSON.parse((fetchMock.mock.calls[2][1] as RequestInit).body as string)).toEqual({ limit: 5 });
    expect(fetchMock.mock.calls[3][0]).toContain("/api/v1/recommendations/run-1");
  });

  it("handles service health, speech synthesis, and network failures", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ status: "ok" }))
      .mockResolvedValueOnce(jsonResponse({ status: "ok", components: { database: "ok" } }))
      .mockResolvedValueOnce(
        jsonResponse({ text: "Incident transcript.", language_code: "en-IN", confidence: 0.9 }),
      )
      .mockResolvedValueOnce(new Response("audio", { headers: { "Content-Type": "audio/mpeg" } }));
    const createObjectUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:assura-audio");
    const audioFile = new File(["audio"], "note.wav", { type: "audio/wav" });

    await expect(api.live()).resolves.toEqual({ status: "ok" });
    await expect(api.ready()).resolves.toMatchObject({ status: "ok" });
    await expect(api.transcribe(audioFile, "en-IN")).resolves.toMatchObject({
      text: "Incident transcript.",
      language_code: "en-IN",
    });
    await expect(api.synthesize("Your policy summary.", "en-IN")).resolves.toBe("blob:assura-audio");
    const [transcriptionUrl, transcriptionInit] = fetchMock.mock.calls[2] as [string, RequestInit];
    const transcriptionBody = transcriptionInit.body as FormData;
    expect(transcriptionUrl).toContain("/api/v1/voice/transcriptions");
    expect(new Headers(transcriptionInit.headers).get("X-Rider-Id")).toBe(RIDER_ID);
    expect(new Headers(transcriptionInit.headers).has("Content-Type")).toBe(false);
    expect(transcriptionBody.get("file")).toBe(audioFile);
    expect(transcriptionBody.get("language")).toBe("en-IN");
    expect(new Headers(fetchMock.mock.calls[3][1].headers).get("X-Rider-Id")).toBe(RIDER_ID);
    expect(JSON.parse(fetchMock.mock.calls[3][1].body as string)).toEqual({
      text: "Your policy summary.",
      language_code: "en-IN",
    });
    createObjectUrl.mockRestore();

    fetchMock.mockRejectedValueOnce(new TypeError("network"));
    await expect(api.listPolicies()).rejects.toMatchObject({
      code: "api_unavailable",
      status: 0,
    });
  });

  it("preserves structured backend errors for UI handling", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        {
          error: {
            code: "rider_consent_required",
            message: "Consent is required.",
            request_id: "request-1",
          },
        },
        409,
      ),
    );

    await expect(
      api.claimIntake(
        {
          description: "Incident details",
          source_channel: "text",
          language_code: "en-IN",
        },
        "intent-2",
      ),
    ).rejects.toMatchObject({
      code: "rider_consent_required",
      requestId: "request-1",
      status: 409,
    });
  });

  it("keeps existing Component 1 policy and shared voice routes", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ items: [], rider_id: RIDER_ID }))
      .mockResolvedValueOnce(jsonResponse({ text: "spoken note" }));

    await api.listPolicies();
    const audio = new File(["audio"], "note.wav", { type: "audio/wav" });
    await api.transcribe(audio, "en-IN");

    expect(fetchMock.mock.calls[0][0]).toContain(`/api/v1/riders/${RIDER_ID}/policies`);
    const [voiceUrl, voiceInit] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(voiceUrl).toContain("/api/v1/voice/transcriptions");
    expect((voiceInit.body as FormData).get("language")).toBe("en-IN");
  });
});
