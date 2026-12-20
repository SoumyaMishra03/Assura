import {
  ArrowRight,
  Check,
  FileCheck2,
  FileText,
  Info,
  LoaderCircle,
  Mic,
  RefreshCw,
  Square,
  Upload,
} from "lucide-react";
import {
  type FormEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { api, ApiError } from "../api";
import type {
  AssessmentStatus,
  ClaimAssessmentStatus,
  ClaimCorrection,
  ClaimDetail,
  ClaimIntake,
  ClaimLog,
  ClaimProfile,
  DecimalValue,
  EvidenceChecklistItem,
  EvidenceType,
  IncidentType,
} from "../types";

export type ClaimView = "claim" | "evidence" | "report";

interface ClaimWorkflowProps {
  view: ClaimView;
  active: boolean;
  onNavigate: (view: ClaimView) => void;
  onError: (message: string) => void;
  onToast: (message: string) => void;
}

interface ProfileDraft {
  incident_type: IncidentType;
  incident_summary: string;
  incident_at: string;
  incident_location: string;
  estimated_income_loss_inr: string;
  injury_or_damage: string;
  involved_parties: string;
  work_context: string;
  evidence_available: string;
}

interface IntentKey {
  signature: string;
  key: string;
  payload?: object;
}

const incidentOptions: { value: IncidentType; label: string }[] = [
  { value: "accident", label: "Accident" },
  { value: "hospitalization", label: "Hospitalization" },
  { value: "bandh", label: "Bandh" },
  { value: "severe_weather", label: "Severe weather" },
  { value: "breakdown", label: "Breakdown" },
  { value: "other", label: "Other" },
];

const evidenceOptions: { value: EvidenceType; label: string }[] = [
  { value: "photo", label: "Photo" },
  { value: "medical_bill", label: "Medical bill" },
  { value: "fir", label: "FIR" },
  { value: "platform_shift_log", label: "Platform shift log" },
  { value: "weather_record", label: "Weather record" },
  { value: "repair_receipt", label: "Repair receipt" },
  { value: "other", label: "Other" },
];

const readinessLabels: Record<ClaimAssessmentStatus["assessment_status"], string> = {
  not_started: "Not assessed",
  pending: "Queued",
  running: "Preparing report",
  succeeded: "Report ready",
  failed: "Assessment failed",
  stale: "Report needs refresh",
};

function getErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    const category =
      error.code === "rider_consent_required"
        ? "Consent required."
        : error.code === "api_unavailable"
          ? "Assura API unavailable."
          : /provider|quota|rate_limit|openrouter|sarvam/i.test(error.code)
            ? "A voice or assessment provider is unavailable or has reached its quota."
            : "";
    const requestId = error.requestId ? ` (Request ID: ${error.requestId})` : "";
    return `${category ? `${category} ` : ""}${error.message}${requestId}`;
  }
  return error instanceof Error ? error.message : fallback;
}

function createIntentKey(
  reference: { current: IntentKey | null },
  signature: string,
  payload?: object,
): string {
  if (
    reference.current?.signature === signature &&
    reference.current.payload === payload
  ) {
    return reference.current.key;
  }
  const key = crypto.randomUUID();
  reference.current = { signature, key, payload };
  return key;
}

function toList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function fromList(value: string[]): string {
  return value.join(", ");
}

function toDecimalString(value: DecimalValue | null): string {
  return value == null ? "" : String(value);
}

function toLocalDateTime(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const localDate = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return localDate.toISOString().slice(0, 16);
}

function toIsoDateTime(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

function profileToDraft(profile: ClaimProfile): ProfileDraft {
  return {
    incident_type: profile.incident_type,
    incident_summary: profile.incident_summary,
    incident_at: toLocalDateTime(profile.incident_at),
    incident_location: profile.incident_location ?? "",
    estimated_income_loss_inr: toDecimalString(profile.estimated_income_loss_inr),
    injury_or_damage: fromList(profile.injury_or_damage),
    involved_parties: fromList(profile.involved_parties),
    work_context: profile.work_context ?? "",
    evidence_available: fromList(profile.evidence_available),
  };
}

function draftToCorrection(draft: ProfileDraft, profile: ClaimProfile): ClaimCorrection {
  const correction: ClaimCorrection = {};
  const incidentAt = toIsoDateTime(draft.incident_at);
  if (draft.incident_type !== profile.incident_type) {
    correction.incident_type = draft.incident_type;
  }
  if (draft.incident_summary.trim() !== profile.incident_summary) {
    correction.incident_summary = draft.incident_summary.trim();
  }
  if (draft.incident_at !== toLocalDateTime(profile.incident_at)) {
    correction.incident_at = incidentAt;
  }
  if (draft.incident_location.trim() !== (profile.incident_location ?? "")) {
    correction.incident_location = draft.incident_location.trim() || null;
  }
  const income = draft.estimated_income_loss_inr.trim();
  if (income !== toDecimalString(profile.estimated_income_loss_inr)) {
    correction.estimated_income_loss_inr = income || null;
  }
  const injuryOrDamage = toList(draft.injury_or_damage);
  if (JSON.stringify(injuryOrDamage) !== JSON.stringify(profile.injury_or_damage)) {
    correction.injury_or_damage = injuryOrDamage;
  }
  const involvedParties = toList(draft.involved_parties);
  if (JSON.stringify(involvedParties) !== JSON.stringify(profile.involved_parties)) {
    correction.involved_parties = involvedParties;
  }
  if (draft.work_context.trim() !== (profile.work_context ?? "")) {
    correction.work_context = draft.work_context.trim() || null;
  }
  const evidenceAvailable = toList(draft.evidence_available);
  if (JSON.stringify(evidenceAvailable) !== JSON.stringify(profile.evidence_available)) {
    correction.evidence_available = evidenceAvailable;
  }
  return correction;
}

function ActionButton({
  children,
  onClick,
  type = "button",
  variant = "ink",
  disabled = false,
}: {
  children: ReactNode;
  onClick?: () => void;
  type?: "button" | "submit";
  variant?: "ink" | "red" | "outline" | "quiet";
  disabled?: boolean;
}) {
  return (
    <button
      className={`button button--${variant}`}
      type={type}
      onClick={onClick}
      disabled={disabled}
    >
      {children}
    </button>
  );
}

function Stamp({
  children,
  tone = "ink",
}: {
  children: ReactNode;
  tone?: "ink" | "red" | "yellow" | "green";
}) {
  return <span className={`stamp stamp--${tone}`}>{children}</span>;
}

function Field({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <label className="field claim-field">
      <span>{label}</span>
      {children}
    </label>
  );
}

export function ClaimWorkflow({ view, active: isActive, onNavigate, onError, onToast }: ClaimWorkflowProps) {
  const [claim, setClaim] = useState<ClaimDetail | null>(null);
  const [intakeResult, setIntakeResult] = useState<ClaimIntake | null>(null);
  const [description, setDescription] = useState("");
  const [descriptionError, setDescriptionError] = useState("");
  const [language, setLanguage] = useState("en-IN");
  const [voiceFile, setVoiceFile] = useState<File | null>(null);
  const [voiceRecording, setVoiceRecording] = useState(false);
  const [microphonePending, setMicrophonePending] = useState(false);
  const [voiceElapsedSeconds, setVoiceElapsedSeconds] = useState(0);
  const [voiceDurationSeconds, setVoiceDurationSeconds] = useState(0);
  const [transcriptPreview, setTranscriptPreview] = useState("");
  const [intakeBusy, setIntakeBusy] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [transcriptionBusy, setTranscriptionBusy] = useState(false);
  const [profileDraft, setProfileDraft] = useState<ProfileDraft | null>(null);
  const [correctionBusy, setCorrectionBusy] = useState(false);
  const [evidenceType, setEvidenceType] = useState<EvidenceType>("photo");
  const [evidenceFile, setEvidenceFile] = useState<File | null>(null);
  const [evidenceDescription, setEvidenceDescription] = useState("");
  const [evidenceBusy, setEvidenceBusy] = useState(false);
  const [checklist, setChecklist] = useState<EvidenceChecklistItem[] | null>(null);
  const [assessment, setAssessment] = useState<ClaimAssessmentStatus | null>(null);
  const [assessmentBusy, setAssessmentBusy] = useState(false);
  const [statusLoading, setStatusLoading] = useState(false);
  const [pollError, setPollError] = useState("");
  const [pollTick, setPollTick] = useState(0);
  const [localLog, setLocalLog] = useState<ClaimLog | null>(null);
  const [confirmLocalLog, setConfirmLocalLog] = useState(false);
  const [logBusy, setLogBusy] = useState(false);
  const textIntent = useRef<IntentKey | null>(null);
  const voiceIntent = useRef<IntentKey | null>(null);
  const descriptionInputRef = useRef<HTMLTextAreaElement | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const voiceChunksRef = useRef<Blob[]>([]);
  const discardRecordingRef = useRef(false);
  const mountedRef = useRef(true);
  const microphonePendingRef = useRef(false);
  const recordingRequestRef = useRef(0);
  const recordingStartedAtRef = useRef(0);
  const autoStopTimerRef = useRef<number | null>(null);
  const elapsedTimerRef = useRef<number | null>(null);
  const claimId = claim?.claim_id ?? intakeResult?.claim_id ?? null;
  const profile = claim?.profile ?? intakeResult?.profile ?? null;

  const clearVoiceTimers = useCallback(() => {
    if (autoStopTimerRef.current !== null) {
      window.clearTimeout(autoStopTimerRef.current);
      autoStopTimerRef.current = null;
    }
    if (elapsedTimerRef.current !== null) {
      window.clearInterval(elapsedTimerRef.current);
      elapsedTimerRef.current = null;
    }
  }, []);

  const releaseMicrophone = useCallback(() => {
    mediaStreamRef.current?.getTracks().forEach((track) => track.stop());
    mediaStreamRef.current = null;
  }, []);

  const stopVoiceRecording = useCallback(() => {
    clearVoiceTimers();
    const recorder = mediaRecorderRef.current;
    if (recorder?.state === "recording") recorder.stop();
  }, [clearVoiceTimers]);

  const discardVoiceRecording = useCallback(() => {
    recordingRequestRef.current += 1;
    discardRecordingRef.current = true;
    clearVoiceTimers();
    voiceChunksRef.current = [];
    const recorder = mediaRecorderRef.current;
    if (recorder?.state === "recording") {
      recorder.stop();
    } else {
      mediaRecorderRef.current = null;
      releaseMicrophone();
    }
    if (mountedRef.current) {
      setVoiceRecording(false);
      setVoiceFile(null);
      setMicrophonePending(false);
    }
    microphonePendingRef.current = false;
  }, [clearVoiceTimers, releaseMicrophone]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      discardVoiceRecording();
    };
  }, [discardVoiceRecording]);

  useEffect(() => {
    if (!isActive || view !== "claim") discardVoiceRecording();
  }, [discardVoiceRecording, isActive, view]);

  const startVoiceRecording = async () => {
    if (microphonePendingRef.current) return;
    onError("");
    setVoiceFile(null);
    setTranscriptPreview("");
    setVoiceElapsedSeconds(0);
    setVoiceDurationSeconds(0);
    discardRecordingRef.current = false;
    voiceChunksRef.current = [];
    voiceIntent.current = null;

    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      onError("Microphone recording is not available in this browser. Use text intake instead.");
      return;
    }

    microphonePendingRef.current = true;
    setMicrophonePending(true);
    const requestId = ++recordingRequestRef.current;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (
        !mountedRef.current ||
        requestId !== recordingRequestRef.current ||
        discardRecordingRef.current
      ) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      mediaStreamRef.current = stream;
      const mimeType = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find(
        (candidate) =>
          typeof MediaRecorder.isTypeSupported === "function" &&
          MediaRecorder.isTypeSupported(candidate),
      );
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;
      recordingStartedAtRef.current = Date.now();
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) voiceChunksRef.current.push(event.data);
      };
      recorder.onerror = () => {
        discardRecordingRef.current = true;
        clearVoiceTimers();
        releaseMicrophone();
        if (mountedRef.current) {
          setVoiceRecording(false);
          onError("The microphone recording stopped unexpectedly. Try again or use text intake.");
        }
        if (recorder.state === "recording") recorder.stop();
      };
      recorder.onstop = () => {
        releaseMicrophone();
        mediaRecorderRef.current = null;
        if (discardRecordingRef.current || !mountedRef.current) {
          voiceChunksRef.current = [];
          return;
        }
        const elapsed = Math.min(
          30,
          Math.max(1, Math.ceil((Date.now() - recordingStartedAtRef.current) / 1000)),
        );
        setVoiceRecording(false);
        setVoiceElapsedSeconds(elapsed);
        setVoiceDurationSeconds(elapsed);
        const recordedType = recorder.mimeType || "audio/webm";
        const mediaType = recordedType.split(";")[0] || "audio/webm";
        const audio = new Blob(voiceChunksRef.current, { type: mediaType });
        voiceChunksRef.current = [];
        if (!audio.size) {
          onError("No audio was captured. Check microphone access and record again.");
          return;
        }
        const extension =
          mediaType === "audio/mp4" ? "m4a" : mediaType === "audio/ogg" ? "ogg" : "webm";
        const file = new File([audio], `claim-voice.${extension}`, { type: mediaType });
        setVoiceFile(file);
        onToast(`Voice recording ready (${elapsed} seconds). Choose how to continue.`);
      };
      recorder.start();
      setVoiceRecording(true);
      autoStopTimerRef.current = window.setTimeout(stopVoiceRecording, 30_000);
      elapsedTimerRef.current = window.setInterval(() => {
        setVoiceElapsedSeconds(
          Math.min(30, Math.floor((Date.now() - recordingStartedAtRef.current) / 1000)),
        );
      }, 250);
    } catch (error) {
      releaseMicrophone();
      if (requestId !== recordingRequestRef.current) return;
      setVoiceRecording(false);
      const name = error instanceof DOMException ? error.name : "";
      onError(
        name === "NotAllowedError" || name === "SecurityError"
          ? "Microphone access was denied. Allow access in your browser settings or use text intake."
          : name === "NotFoundError"
            ? "No microphone was found. Connect one or use text intake."
            : "Could not start microphone recording. Check your microphone and try again.",
      );
    } finally {
      if (requestId === recordingRequestRef.current) {
        microphonePendingRef.current = false;
        if (mountedRef.current) setMicrophonePending(false);
      }
    }
  };

  const refreshClaim = async (id: string, syncProfileDraft = true) => {
    const current = await api.claim(id);
    setClaim(current);
    if (syncProfileDraft) setProfileDraft(profileToDraft(current.profile));
    return current;
  };

  const resetWorkflow = () => {
    discardVoiceRecording();
    setClaim(null);
    setIntakeResult(null);
    setDescription("");
    setDescriptionError("");
    setTranscriptPreview("");
    setProfileDraft(null);
    setChecklist(null);
    setAssessment(null);
    setLocalLog(null);
    setConfirmLocalLog(false);
    textIntent.current = null;
    voiceIntent.current = null;
    onError("");
  };

  const acceptIntake = async (result: ClaimIntake) => {
    setIntakeResult(result);
    setDescriptionError("");
    setProfileDraft(profileToDraft(result.profile));
    setClaim(null);
    setChecklist(null);
    setAssessment(null);
    setLocalLog(null);
    setConfirmLocalLog(false);
    onToast(
      result.duplicate
        ? "This intake already exists; the existing claim was loaded."
        : "Incident details saved in Assura.",
    );
    try {
      await refreshClaim(result.claim_id);
    } catch (error) {
      onError(
        `The claim was created, but its details could not be reloaded. ${getErrorMessage(
          error,
          "Try opening this claim again.",
        )}`,
      );
    }
  };

  const submitTextIntake = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const normalizedDescription = description.trim().replace(/\s+/g, " ");
    if (normalizedDescription.length < 3) {
      setDescriptionError("Describe what happened in at least three characters.");
      onError("");
      descriptionInputRef.current?.focus();
      return;
    }
    setDescriptionError("");
    const signature = `${language}|${normalizedDescription}`;
    const idempotencyKey = createIntentKey(textIntent, signature);
    setIntakeBusy(true);
    onError("");
    try {
      const result = await api.claimIntake(
        {
          description: normalizedDescription,
          source_channel: "text",
          language_code: language,
        },
        idempotencyKey,
      );
      textIntent.current = null;
      await acceptIntake(result);
    } catch (error) {
      onError(getErrorMessage(error, "Claim intake could not be completed."));
    } finally {
      setIntakeBusy(false);
    }
  };

  const submitVoiceIntake = async () => {
    if (!voiceFile) {
      onError("Record a voice note before starting voice intake.");
      return;
    }
    const signature = `${voiceFile.name}|${voiceFile.size}|${voiceFile.lastModified}|${language}`;
    const idempotencyKey = createIntentKey(voiceIntent, signature, voiceFile);
    setVoiceBusy(true);
    onError("");
    try {
      const result = await api.voiceClaimIntake(voiceFile, language, idempotencyKey);
      voiceIntent.current = null;
      await acceptIntake(result);
    } catch (error) {
      onError(getErrorMessage(error, "Voice claim intake could not be completed."));
    } finally {
      setVoiceBusy(false);
    }
  };

  const transcribeOnly = async () => {
    if (!voiceFile) {
      onError("Record a voice note before transcribing.");
      return;
    }
    setTranscriptionBusy(true);
    onError("");
    try {
      const result = await api.transcribe(voiceFile, language);
      setTranscriptPreview(result.text);
      onToast(`Voice note transcribed in ${result.language_code}; no claim was created.`);
    } catch (error) {
      onError(getErrorMessage(error, "Voice transcription failed."));
    } finally {
      setTranscriptionBusy(false);
    }
  };

  const saveCorrection = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!claim || !profileDraft) return;
    const correction = draftToCorrection(profileDraft, claim.profile);
    if (Object.keys(correction).length === 0) {
      onToast("No changes to save.");
      return;
    }
    if (correction.incident_summary === "") {
      onError("Add a short incident summary before saving.");
      return;
    }
    setCorrectionBusy(true);
    onError("");
    try {
      const updated = await api.correctClaim(claim.claim_id, correction);
      setClaim(updated);
      setIntakeResult(null);
      setProfileDraft(profileToDraft(updated.profile));
      setAssessment((previous) =>
        previous ? { ...previous, assessment_status: "stale" } : null,
      );
      setLocalLog(null);
      setConfirmLocalLog(false);
      onToast("Claim details updated; any earlier readiness report is stale.");
    } catch (error) {
      onError(getErrorMessage(error, "Claim corrections could not be saved."));
    } finally {
      setCorrectionBusy(false);
    }
  };

  const uploadEvidence = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!claimId || !evidenceFile) {
      onError("Choose a file before uploading evidence.");
      return;
    }
    setEvidenceBusy(true);
    onError("");
    try {
      const result = await api.uploadClaimEvidence(
        claimId,
        evidenceType,
        evidenceFile,
        evidenceDescription,
      );
      setChecklist(result.checklist);
      setEvidenceFile(null);
      setEvidenceDescription("");
      setAssessment((previous) =>
        previous ? { ...previous, assessment_status: "stale" } : null,
      );
      setLocalLog(null);
      setConfirmLocalLog(false);
      onToast(
        result.duplicate
          ? "This evidence file was already attached to the claim."
          : "Evidence uploaded; its verification status is pending.",
      );
      try {
        await refreshClaim(claimId, false);
      } catch (error) {
        onError(
          `Evidence was uploaded, but claim details could not be reloaded. ${getErrorMessage(
            error,
            "Try checking the claim again.",
          )}`,
        );
      }
    } catch (error) {
      onError(getErrorMessage(error, "Evidence could not be uploaded."));
    } finally {
      setEvidenceBusy(false);
    }
  };

  const readReadiness = async (id: string) => {
    setStatusLoading(true);
    setPollError("");
    try {
      const result = await api.claimReadiness(id);
      setAssessment(result);
      if (result.report) setChecklist(result.report.missing_evidence);
      if (result.assessment_status === "pending" || result.assessment_status === "running") {
        setPollTick((tick) => tick + 1);
      }
    } catch (error) {
      setPollError(getErrorMessage(error, "Readiness status could not be loaded."));
    } finally {
      setStatusLoading(false);
    }
  };

  const startAssessment = async () => {
    if (!claimId) return;
    setAssessmentBusy(true);
    setPollError("");
    onError("");
    try {
      const result = await api.assessClaim(claimId);
      setAssessment(result);
      if (result.report) setChecklist(result.report.missing_evidence);
      if (result.assessment_status === "pending" || result.assessment_status === "running") {
        setPollTick((tick) => tick + 1);
      }
      onToast(
        result.report
          ? "Readiness report is ready."
          : "Assessment queued; this page will check for the report.",
      );
    } catch (error) {
      onError(getErrorMessage(error, "Assessment could not be started."));
    } finally {
      setAssessmentBusy(false);
    }
  };

  const logLocally = async () => {
    if (!claimId || !confirmLocalLog) return;
    setLogBusy(true);
    onError("");
    try {
      const result = await api.logClaim(claimId);
      setLocalLog(result);
      setConfirmLocalLog(false);
      onToast("Claim logged in Assura only; nothing was sent to an insurer.");
      try {
        await refreshClaim(claimId, false);
      } catch (error) {
        onError(
          `The claim was logged locally, but its status could not be reloaded. ${getErrorMessage(
            error,
            "Try opening the status again.",
          )}`,
        );
      }
    } catch (error) {
      onError(getErrorMessage(error, "Claim could not be logged locally."));
    } finally {
      setLogBusy(false);
    }
  };

  useEffect(() => {
    if (!isActive || view !== "report" || !claimId || assessment !== null) return;
    let active = true;
    setStatusLoading(true);
    void api
      .claimReadiness(claimId)
      .then((result) => {
        if (!active) return;
        setStatusLoading(false);
        setAssessment(result);
        if (result.report) setChecklist(result.report.missing_evidence);
        if (result.assessment_status === "pending" || result.assessment_status === "running") {
          setPollTick((tick) => tick + 1);
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setStatusLoading(false);
          setPollError(getErrorMessage(error, "Readiness status could not be loaded."));
        }
      });
    return () => {
      active = false;
    };
  }, [isActive, assessment, claimId, view]);

  useEffect(() => {
    const status = assessment?.assessment_status;
    if (
      view !== "report" ||
      !isActive ||
      !claimId ||
      (status !== "pending" && status !== "running")
    ) {
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      void api
        .claimReadiness(claimId)
        .then((result) => {
          if (!active) return;
          setAssessment(result);
          if (result.report) setChecklist(result.report.missing_evidence);
          if (result.assessment_status === "pending" || result.assessment_status === "running") {
            setPollTick((tick) => tick + 1);
          }
        })
        .catch((error: unknown) => {
          if (active) setPollError(getErrorMessage(error, "Readiness polling failed."));
        });
    }, 1200);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [isActive, assessment?.assessment_status, claimId, pollTick, view]);

  const updateDraft = <K extends keyof ProfileDraft>(key: K, value: ProfileDraft[K]) => {
    setProfileDraft((current) => (current ? { ...current, [key]: value } : current));
  };

  const currentStatus: AssessmentStatus =
    assessment?.assessment_status ?? claim?.assessment_status ?? "not_started";
  const report = assessment?.report ?? null;
  const checklistItems =
    checklist ?? report?.missing_evidence ?? [];

  return (
    <div className={`page page--${view}`}>
      <header className="section-heading">
        <div>
          <p className="eyebrow">ASSURA / COMPONENT 2</p>
          <h1 className="serif-heading">
            {view === "claim"
              ? "ClaimGuard"
              : view === "evidence"
                ? "Evidence register"
                : "Readiness report"}
          </h1>
          <p className="section-heading__description">
            Prepare an incident record and review policy-linked gaps. Assura does not decide coverage
            or submit claims to insurers.
          </p>
        </div>
        {claimId && <Stamp tone={claim?.status === "logged" ? "green" : "yellow"}>{claim?.status ?? "intake"}</Stamp>}
      </header>

      <nav className="claim-workflow-nav" aria-label="Claim preparation steps">
        {(
          [
            ["claim", "01 / INTAKE"],
            ["evidence", "02 / EVIDENCE"],
            ["report", "03 / READINESS"],
          ] as const
        ).map(([target, label]) => (
          <button
            aria-current={view === target ? "step" : undefined}
            className={view === target ? "is-active" : ""}
            key={target}
            onClick={() => onNavigate(target)}
            type="button"
          >
            {label}
          </button>
        ))}
      </nav>

      {!claimId && view !== "claim" && (
        <div className="claim-empty-state">
          <Info size={20} aria-hidden="true" />
          <div>
            <b>Start with an incident report.</b>
            <p>Evidence and readiness are attached to a real claim record.</p>
          </div>
          <ActionButton onClick={() => onNavigate("claim")} variant="outline">
            Go to intake <ArrowRight size={16} aria-hidden="true" />
          </ActionButton>
        </div>
      )}

      {view === "claim" && (
        <div className="claim-plan claim-workflow">
          <aside className="claim-plan__rail">
            <span className="eyebrow">CLAIMGUARD / PREPARATION</span>
            <h2>Record what happened.</h2>
            <p>Incident details are sent to Assura for structured preparation and remain scoped to this rider.</p>
            <ol className="claim-plan__steps">
              <li><b>01</b><span>Tell your story</span></li>
              <li><b>02</b><span>Review extracted details</span></li>
              <li><b>03</b><span>Collect evidence</span></li>
              <li><b>04</b><span>Review readiness</span></li>
              <li><b>05</b><span>Log locally if ready</span></li>
            </ol>
          </aside>
          <div className="claim-plan__content">
            <section className="claim-plan__section">
              <p className="eyebrow">01 / TEXT INTAKE</p>
              <h2>Tell Assura what happened.</h2>
              <form className="claim-form" onSubmit={submitTextIntake}>
                <Field label="Incident description">
                  <textarea
                    aria-label="Incident description"
                    aria-describedby={descriptionError ? "claim-description-error" : "claim-description-hint"}
                    aria-invalid={descriptionError ? true : undefined}
                    maxLength={10_000}
                    onChange={(event) => {
                      const value = event.target.value;
                      setDescription(value);
                      onError("");
                      if (value.trim().replace(/\s+/g, " ").length >= 3) {
                        setDescriptionError("");
                      }
                    }}
                    placeholder="For example: I slipped during a delivery shift and hurt my wrist."
                    required
                    ref={descriptionInputRef}
                    rows={5}
                    value={description}
                  />
                  <small id="claim-description-hint">
                    Include what happened and, if you know it, when and where.
                  </small>
                  {descriptionError && (
                    <small id="claim-description-error" className="field-error" role="alert">
                      {descriptionError}
                    </small>
                  )}
                </Field>
                <Field label="Description language">
                  <select
                    aria-label="Description language"
                    onChange={(event) => setLanguage(event.target.value)}
                    value={language}
                  >
                    <option value="en-IN">English (India)</option>
                    <option value="hi-IN">Hindi</option>
                    <option value="bn-IN">Bengali</option>
                    <option value="kn-IN">Kannada</option>
                    <option value="ta-IN">Tamil</option>
                    <option value="te-IN">Telugu</option>
                  </select>
                </Field>
                <div className="claim-form__actions">
                  <ActionButton type="submit" variant="red" disabled={intakeBusy}>
                    {intakeBusy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <ArrowRight size={16} aria-hidden="true" />}
                    {intakeBusy ? "Saving incident..." : "Create claim record"}
                  </ActionButton>
                  {claimId && (
                    <ActionButton onClick={resetWorkflow} variant="outline">
                      Start another claim
                    </ActionButton>
                  )}
                </div>
              </form>
              <p className="claim-privacy-note">
                <Info size={15} aria-hidden="true" />
                Intake requires granted rider consent. The API rejects saving details if consent is
                missing; this screen cannot grant consent.
              </p>
            </section>

            <section className="claim-plan__section">
              <p className="eyebrow">VOICE / DIRECT CLAIM INTAKE</p>
              <h2>Or report by voice.</h2>
              <p>
                Record a voice note with your microphone, or use the text form above. Assura sends
                the recording to Sarvam for transcription; raw audio is not stored by the backend.
              </p>
              <div className="claim-voice-controls">
                <Field label="Voice note language">
                  <select
                    aria-label="Voice note language"
                    onChange={(event) => setLanguage(event.target.value)}
                    value={language}
                  >
                    <option value="en-IN">English (India)</option>
                    <option value="hi-IN">Hindi</option>
                    <option value="bn-IN">Bengali</option>
                    <option value="kn-IN">Kannada</option>
                    <option value="ta-IN">Tamil</option>
                    <option value="te-IN">Telugu</option>
                  </select>
                </Field>
                <div className="claim-mic-control" aria-busy={voiceRecording}>
                  <p className="claim-mic-status" aria-live="off">
                    {microphonePending
                      ? "Waiting for microphone permission."
                      : voiceRecording
                      ? `Recording · ${voiceElapsedSeconds}s / 30s. Stops automatically.`
                      : voiceFile
                        ? `Voice recording ready (${voiceDurationSeconds} seconds).`
                        : "Record up to 30 seconds. You can review a transcript before using text intake."}
                  </p>
                  <span className="visually-hidden" role="status" aria-live="polite">
                    {microphonePending
                      ? "Waiting for microphone permission. Cancel to return to text intake."
                      : voiceRecording
                      ? "Recording started. It stops automatically after 30 seconds."
                      : voiceFile
                        ? "Voice recording ready to submit or transcribe."
                        : "Microphone recording is not active."}
                  </span>
                  {microphonePending ? (
                    <div className="claim-mic-actions">
                      <ActionButton onClick={discardVoiceRecording} variant="quiet">
                        Cancel
                      </ActionButton>
                    </div>
                  ) : voiceRecording ? (
                    <div className="claim-mic-actions">
                      <ActionButton onClick={stopVoiceRecording} variant="red">
                        <Square size={15} aria-hidden="true" /> Stop recording
                      </ActionButton>
                      <ActionButton onClick={discardVoiceRecording} variant="quiet">
                        Cancel
                      </ActionButton>
                    </div>
                  ) : (
                    <div className="claim-mic-actions">
                      <ActionButton
                        onClick={startVoiceRecording}
                        variant={voiceFile ? "outline" : "ink"}
                        disabled={voiceBusy || transcriptionBusy || microphonePending}
                      >
                        <Mic size={16} aria-hidden="true" />
                        {voiceFile ? "Record again" : "Start voice recording"}
                      </ActionButton>
                      {voiceFile && (
                        <ActionButton onClick={discardVoiceRecording} variant="quiet">
                          Discard recording
                        </ActionButton>
                      )}
                    </div>
                  )}
                </div>
                <ActionButton
                  onClick={submitVoiceIntake}
                  variant="red"
                  disabled={voiceBusy || transcriptionBusy || voiceRecording || microphonePending || !voiceFile}
                >
                  {voiceBusy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <Mic size={16} aria-hidden="true" />}
                  {voiceBusy ? "Creating claim..." : "Create claim from voice"}
                </ActionButton>
                <ActionButton
                  onClick={transcribeOnly}
                  variant="outline"
                  disabled={transcriptionBusy || voiceBusy || voiceRecording || microphonePending || !voiceFile}
                >
                  {transcriptionBusy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <FileText size={16} aria-hidden="true" />}
                  {transcriptionBusy ? "Transcribing..." : "Transcribe only"}
                </ActionButton>
              </div>
              {transcriptPreview && (
                <div className="transcript-slip">
                  <p className="eyebrow">TRANSCRIPT PREVIEW / NOT SAVED AS A CLAIM</p>
                  <p>{transcriptPreview}</p>
                  <ActionButton onClick={() => setDescription(transcriptPreview)} variant="quiet">
                    Use in text intake
                  </ActionButton>
                </div>
              )}
            </section>

            {profile && profileDraft && (
              <section className="claim-plan__section" aria-labelledby="claim-review-title">
                <p className="eyebrow">CLAIM / {claimId}</p>
                <h2 id="claim-review-title">Review the extracted profile.</h2>
                <p>Check these details before asking Assura to assess readiness. Unknown facts stay unknown.</p>
                <div className="claim-followups">
                  <div>
                    <Stamp tone={claim?.status === "logged" ? "green" : "yellow"}>
                      {claim?.status ?? intakeResult?.status ?? "intake"}
                    </Stamp>
                    <span>{intakeResult?.duplicate ? "Existing claim returned for this request." : "Saved to Assura for this rider."}</span>
                  </div>
                  {profile.missing_details.length > 0 && (
                    <section aria-label="Missing details">
                      <b>Details that are still unknown</b>
                      <ul>{profile.missing_details.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>
                    </section>
                  )}
                  {profile.follow_up_questions.length > 0 && (
                    <section aria-label="Follow-up questions">
                      <b>Questions to consider</b>
                      <ul>{profile.follow_up_questions.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>
                    </section>
                  )}
                </div>
                {claim?.status !== "logged" && claim?.status !== "closed" && (
                  <form className="claim-profile-form" onSubmit={saveCorrection}>
                    <div className="claim-profile-grid">
                      <Field label="Incident type">
                        <select
                          aria-label="Incident type"
                          onChange={(event) => updateDraft("incident_type", event.target.value as IncidentType)}
                          value={profileDraft.incident_type}
                        >
                          {incidentOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                        </select>
                      </Field>
                      <Field label="Date and time">
                        <input
                          aria-label="Incident date and time"
                          onChange={(event) => updateDraft("incident_at", event.target.value)}
                          type="datetime-local"
                          value={profileDraft.incident_at}
                        />
                      </Field>
                      <Field label="Location">
                        <input aria-label="Incident location" onChange={(event) => updateDraft("incident_location", event.target.value)} value={profileDraft.incident_location} />
                      </Field>
                      <Field label="Estimated income loss (INR)">
                        <input aria-label="Estimated income loss in INR" min="0" onChange={(event) => updateDraft("estimated_income_loss_inr", event.target.value)} step="0.01" type="number" value={profileDraft.estimated_income_loss_inr} />
                      </Field>
                      <Field label="Incident summary">
                        <textarea aria-label="Incident summary" maxLength={2000} onChange={(event) => updateDraft("incident_summary", event.target.value)} required rows={3} value={profileDraft.incident_summary} />
                      </Field>
                      <Field label="Injury or damage (comma separated)">
                        <textarea aria-label="Injury or damage" onChange={(event) => updateDraft("injury_or_damage", event.target.value)} rows={3} value={profileDraft.injury_or_damage} />
                      </Field>
                      <Field label="People involved (comma separated)">
                        <textarea aria-label="People involved" onChange={(event) => updateDraft("involved_parties", event.target.value)} rows={3} value={profileDraft.involved_parties} />
                      </Field>
                      <Field label="Work / shift context">
                        <textarea aria-label="Work or shift context" maxLength={2000} onChange={(event) => updateDraft("work_context", event.target.value)} rows={3} value={profileDraft.work_context} />
                      </Field>
                      <Field label="Evidence already available (comma separated)">
                        <textarea aria-label="Evidence already available" onChange={(event) => updateDraft("evidence_available", event.target.value)} rows={3} value={profileDraft.evidence_available} />
                      </Field>
                    </div>
                    <ActionButton type="submit" variant="ink" disabled={correctionBusy}>
                      {correctionBusy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <Check size={16} aria-hidden="true" />}
                      {correctionBusy ? "Saving corrections..." : "Save corrections"}
                    </ActionButton>
                  </form>
                )}
                <nav className="claim-plan__related" aria-label="Continue claim preparation">
                  <p className="eyebrow">NEXT / PREPARE YOUR FILE</p>
                  <ActionButton onClick={() => onNavigate("evidence")} variant="outline">
                    Evidence checklist <ArrowRight size={16} aria-hidden="true" />
                  </ActionButton>
                  <ActionButton onClick={() => onNavigate("report")} variant="outline">
                    Readiness report <ArrowRight size={16} aria-hidden="true" />
                  </ActionButton>
                </nav>
              </section>
            )}
          </div>
        </div>
      )}

      {view === "evidence" && claimId && (
        <div className="evidence-workspace">
          <section className="evidence-register-live">
            <div className="evidence-register-live__header">
              <div>
                <p className="eyebrow">CLAIM / {claimId}</p>
                <h2 className="serif-heading">Add evidence to this incident.</h2>
              </div>
              <Stamp>{claim?.status ?? "intake"}</Stamp>
            </div>
            <form className="claim-profile-form" onSubmit={uploadEvidence}>
              <div className="claim-profile-grid">
                <Field label="Evidence type">
                  <select
                    aria-label="Evidence type"
                    onChange={(event) => setEvidenceType(event.target.value as EvidenceType)}
                    value={evidenceType}
                  >
                    {evidenceOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                  </select>
                </Field>
                <Field label="Short description (optional)">
                  <input maxLength={1000} onChange={(event) => setEvidenceDescription(event.target.value)} value={evidenceDescription} />
                </Field>
                <label className="claim-file-picker">
                  <span>Choose a supported file</span>
                  <input
                    accept=".pdf,.docx,.jpg,.jpeg,.png,.json,.txt,application/pdf,image/jpeg,image/png,application/json,text/plain"
                    aria-label="Choose an evidence file"
                    onChange={(event) => setEvidenceFile(event.target.files?.[0] ?? null)}
                    type="file"
                  />
                  {evidenceFile && <small>{evidenceFile.name} · {(evidenceFile.size / 1024 / 1024).toFixed(2)} MB</small>}
                </label>
              </div>
              <div className="claim-form__actions">
                <ActionButton type="submit" variant="red" disabled={evidenceBusy || !evidenceFile}>
                  {evidenceBusy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <Upload size={16} aria-hidden="true" />}
                  {evidenceBusy ? "Uploading..." : "Upload evidence"}
                </ActionButton>
                <span className="claim-privacy-note">
                  Uploading does not mean an item has been verified. Files are checked by the backend.
                </span>
              </div>
            </form>
          </section>

          <div className="evidence-live-grid">
            <section className="evidence-live-card">
              <p className="eyebrow">ATTACHED FILES</p>
              <h2 className="serif-heading">Evidence register</h2>
              {!claim?.evidence.length ? (
                <p className="claim-muted">No evidence has been uploaded for this claim yet.</p>
              ) : (
                <ul className="evidence-live-list">
                  {claim.evidence.map((item) => (
                    <li key={item.evidence_id}>
                      <FileText size={18} aria-hidden="true" />
                      <div>
                        <b>{item.original_filename}</b>
                        <span>{evidenceLabel(item.evidence_type)} · {formatDate(item.uploaded_at)}</span>
                        <span>{item.description || "No description provided"}</span>
                      </div>
                      <Stamp tone={item.verification_status === "accepted" ? "green" : item.verification_status === "rejected" ? "red" : "yellow"}>{item.verification_status}</Stamp>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <Checklist items={checklistItems} />
          </div>
          <nav className="claim-plan__related" aria-label="Continue claim preparation">
            <p className="eyebrow">NEXT / READINESS</p>
            <ActionButton onClick={() => onNavigate("claim")} variant="outline">
              Review intake <ArrowRight size={16} aria-hidden="true" />
            </ActionButton>
            <ActionButton onClick={() => onNavigate("report")} variant="ink">
              Prepare readiness report <ArrowRight size={16} aria-hidden="true" />
            </ActionButton>
          </nav>
        </div>
      )}

      {view === "report" && claimId && (
        <div className="readiness-workspace">
          <section className="readiness-control">
            <div>
              <p className="eyebrow">CLAIM / {claimId}</p>
              <h2 className="serif-heading">Check the preparation gaps.</h2>
              <p>Assura compares this incident with policies owned by the configured rider and returns source-cited preparation notes.</p>
            </div>
            <div className="readiness-control__actions">
              <Stamp tone={currentStatus === "succeeded" ? "green" : currentStatus === "failed" ? "red" : currentStatus === "stale" ? "yellow" : "ink"}>
                {readinessLabels[currentStatus]}
              </Stamp>
              <ActionButton onClick={startAssessment} variant="red" disabled={assessmentBusy || statusLoading || currentStatus === "pending" || currentStatus === "running"}>
                {assessmentBusy || statusLoading ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <RefreshCw size={16} aria-hidden="true" />}
                {currentStatus === "stale" || currentStatus === "failed" ? "Refresh assessment" : "Assess readiness"}
              </ActionButton>
            </div>
          </section>

          {pollError && (
            <div className="claim-inline-error" role="alert">
              <Info size={16} aria-hidden="true" />
              <span>{pollError}</span>
              <ActionButton onClick={() => void readReadiness(claimId)} variant="outline">Check again</ActionButton>
            </div>
          )}
          {(currentStatus === "pending" || currentStatus === "running") && (
            <div className="claim-pending" role="status" aria-live="polite">
              <LoaderCircle className="spin" size={19} aria-hidden="true" />
              <span>Assessment is running. This page will update when a report is ready.</span>
            </div>
          )}

          {currentStatus === "stale" && (
            <div className="claim-stale-notice" role="status">
              <Info size={17} aria-hidden="true" />
              <span>Claim, evidence, or policy details changed. Any previous report below is stale and must not be treated as current.</span>
            </div>
          )}

          {report && <ReadinessReport report={report} stale={currentStatus === "stale"} />}
          {currentStatus === "failed" && !report && (
            <div className="claim-empty-state" role="status">
              <Info size={19} aria-hidden="true" />
              <div><b>Assessment did not complete.</b><p>Try again later. This is not a coverage decision.</p></div>
            </div>
          )}

          <section className="local-log-card">
            <div>
              <p className="eyebrow">FINAL STEP / ASSURA RECORD</p>
              <h2 className="serif-heading">Log the prepared claim locally.</h2>
              <p>This records the claim in Assura only. It does not send anything to an insurer, broker, or payment provider.</p>
            </div>
            {localLog || claim?.status === "logged" ? (
              <div className="local-log-confirmed" role="status">
                <Check size={18} aria-hidden="true" />
                <span>
                  Logged in Assura on {formatDate(localLog?.logged_at ?? claim?.logged_at ?? "")}.
                  {localLog?.report_version != null && ` Report version ${localLog.report_version}.`}
                  {" "}No insurer submission was made.
                </span>
              </div>
            ) : (
              <div className="local-log-actions">
                <label className="local-log-consent">
                  <input
                    checked={confirmLocalLog}
                    onChange={(event) => setConfirmLocalLog(event.target.checked)}
                    type="checkbox"
                  />
                  <span>I understand this only logs a record in Assura; it does not submit a claim.</span>
                </label>
                <ActionButton onClick={logLocally} variant="ink" disabled={!confirmLocalLog || logBusy}>
                  {logBusy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <FileCheck2 size={16} aria-hidden="true" />}
                  {logBusy ? "Logging locally..." : "Log claim in Assura"}
                </ActionButton>
              </div>
            )}
            {localLog?.caveats.map((caveat, index) => (
              <p className="local-log-caveat" key={`${caveat}-${index}`}>{caveat}</p>
            ))}
          </section>
          <nav className="claim-plan__related" aria-label="Continue claim preparation">
            <ActionButton onClick={() => onNavigate("evidence")} variant="outline">
              Review evidence <ArrowRight size={16} aria-hidden="true" />
            </ActionButton>
            <ActionButton onClick={() => onNavigate("claim")} variant="outline">
              Edit incident details <ArrowRight size={16} aria-hidden="true" />
            </ActionButton>
          </nav>
        </div>
      )}
    </div>
  );
}

function evidenceLabel(value: EvidenceType): string {
  return evidenceOptions.find((option) => option.value === value)?.label ?? value;
}

function formatDate(value: string): string {
  if (!value) return "time unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function Checklist({ items }: { items: EvidenceChecklistItem[] }) {
  return (
    <section className="evidence-live-card">
      <p className="eyebrow">SERVER CHECKLIST</p>
      <h2 className="serif-heading">What may help?</h2>
      {!items.length ? (
        <p className="claim-muted">No checklist is available yet. Upload evidence or generate a readiness report.</p>
      ) : (
        <ul className="checklist-live-list">
          {items.map((item, index) => (
            <li key={`${item.evidence_type}-${item.source_clause_id ?? index}`}>
              <div className="checklist-live-list__title">
                <b>{evidenceLabel(item.evidence_type)}</b>
                <Stamp tone={item.status === "provided" ? "green" : item.required ? "yellow" : "ink"}>{item.status.replaceAll("_", " ")}</Stamp>
              </div>
              <p>{item.rationale}</p>
              {item.required && <small>Required by the supplied policy context</small>}
            </li>
          ))}
        </ul>
      )}
      <p className="claim-privacy-note">
        Incident-based suggestions are not automatically policy requirements. “Unknown” does not mean “not covered.”
      </p>
    </section>
  );
}

function ReadinessReport({
  report,
  stale,
}: {
  report: NonNullable<ClaimAssessmentStatus["report"]>;
  stale: boolean;
}) {
  const readinessLabel: Record<typeof report.readiness_band, string> = {
    needs_information: "More information needed",
    potentially_ready_for_review: "Potentially ready for review",
    no_matching_policy: "No matching policy found",
  };

  return (
    <article className={`readiness-report${stale ? " readiness-report--stale" : ""}`}>
      <header>
        <div>
          <p className="eyebrow">READINESS / VERSION {report.version}{stale ? " / STALE" : ""}</p>
          <h2 className="serif-heading">{readinessLabel[report.readiness_band]}</h2>
        </div>
        <Stamp tone={stale ? "yellow" : "ink"}>{stale ? "Previous report" : formatDate(report.created_at)}</Stamp>
      </header>
      <div className="readiness-report__body">
        <p className="readiness-report__text">{report.report_text}</p>
        <p className="readiness-report__disclaimer"><Info size={15} aria-hidden="true" />{report.disclaimer}</p>
        <div className="readiness-factor-grid">
          <FactorList title="Supporting factors" items={report.supporting_factors} />
          <FactorList title="Weakening factors" items={report.weakening_factors} />
          <FactorList title="Potential risks" items={report.potential_rejection_risks} />
          <FactorList title="Recommended actions" items={report.recommended_actions} />
        </div>
        <section className="readiness-report__section">
          <p className="eyebrow">POLICY ASSESSMENTS</p>
          {!report.assessments.length ? (
            <p className="claim-muted">No rider-owned policy matched this incident.</p>
          ) : (
            report.assessments.map((assessment) => (
              <article className="policy-assessment-card" key={assessment.assessment_id}>
                <div className="policy-assessment-card__header">
                  <div>
                    <span className="eyebrow">POLICY / {assessment.policy_id}</span>
                    <h3>{assessment.outcome.replaceAll("_", " ")}</h3>
                  </div>
                  <span className="fit-index">
                    Relative fit index {Number(assessment.fit_score).toFixed(0)}/100
                    <small>{assessment.fit_score_label}</small>
                  </span>
                </div>
                <p>{assessment.rationale}</p>
                <FactorList title="Supporting" items={assessment.supporting_factors} />
                <FactorList title="Weakening" items={assessment.weakening_factors} />
                {!!assessment.citations.length && (
                  <section className="citation-list" aria-label="Policy source citations">
                    <p className="eyebrow">SOURCE NOTES</p>
                    {assessment.citations.map((citation) => (
                      <blockquote key={citation.clause_id}>
                        <p>“{citation.excerpt}”</p>
                        <footer>
                          {citation.document_name} · page {citation.page_number} · {citation.category}
                          {citation.extraction_method && ` · ${citation.extraction_method}`}
                          {citation.extraction_confidence != null &&
                            ` · extraction confidence ${Number(citation.extraction_confidence).toFixed(2)}`}
                        </footer>
                      </blockquote>
                    ))}
                  </section>
                )}
              </article>
            ))
          )}
        </section>
        <Checklist items={report.missing_evidence} />
      </div>
    </article>
  );
}

function FactorList({ title, items }: { title: string; items: string[] }) {
  return (
    <section className="factor-list">
      <h3>{title}</h3>
      {items.length ? (
        <ul>{items.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>
      ) : (
        <p className="claim-muted">None reported.</p>
      )}
    </section>
  );
}
