import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Check,
  ChevronRight,
  CircleAlert,
  ClipboardList,
  FileCheck2,
  FilePlus2,
  FileText,
  Info,
  LoaderCircle,
  Mic,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  Upload,
  Volume2,
  X,
} from "lucide-react";
import {
  type FormEvent,
  type Ref,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { ClaimWorkflow, type ClaimView } from "./claims/ClaimWorkflow";
import { api, apiOrigin, ApiError, RIDER_ID } from "./api";
import { DEMO_BEHAVIOR, DEMO_DETAIL, DEMO_POLICIES } from "./demo";
import scooterRider from "../../img/drawing-man-riding-scooter-with-box-front_349618-44625.avif";
import type {
  BehaviorProfile,
  BehaviorVoiceDraft,
  DocumentStatus,
  PolicyDetail,
  PolicyListItem,
  RecommendationRun,
  VoiceLanguage,
} from "./types";

type View = "desk" | "policies" | "recommendations" | "claim" | "evidence" | "report";
type Connection = "checking" | "connected" | "degraded" | "offline";

const PRIMARY_NAV: { id: View; label: string; icon: typeof BookOpen }[] = [
  { id: "desk", label: "Dashboard", icon: BookOpen },
  { id: "policies", label: "My policies", icon: FileText },
  { id: "recommendations", label: "Cover options", icon: Sparkles },
];
const CLAIM_NAV: { id: View; label: string; icon: typeof BookOpen }[] = [
  { id: "claim", label: "ClaimGuard", icon: ShieldAlert },
  { id: "evidence", label: "Evidence", icon: ClipboardList },
  { id: "report", label: "Reports", icon: FileCheck2 },
];

function cn(...values: (string | false | null | undefined)[]) {
  return values.filter(Boolean).join(" ");
}

function formatDate(value: string | null | undefined) {
  if (!value) return "Date not stated";
  const date = new Date(`${value.slice(0, 10)}T12:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(date);
}

function formatMoney(value: number | null | undefined) {
  if (value == null) return "Not stated";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(value);
}

const SPEECH_TEXT_LIMIT = 2000;
const ENGLISH_SPEECH_LANGUAGE: VoiceLanguage = {
  code: "en-IN",
  label: "English (India)",
  speech_input: false,
  translation: false,
  speech_output: true,
};

function splitSpeechText(value: string): string[] {
  const text = value.trim();
  if (!text) return [];

  const chunks: string[] = [];
  let current = "";
  const flush = () => {
    if (current.trim()) chunks.push(current.trim());
    current = "";
  };
  const units = text.split(/(?<=[.!?।！？])\s+|\n+/u).filter(Boolean);

  for (const unit of units) {
    if (unit.length <= SPEECH_TEXT_LIMIT) {
      if (current && current.length + unit.length + 1 > SPEECH_TEXT_LIMIT) flush();
      current = current ? `${current} ${unit}` : unit;
      continue;
    }

    for (const word of unit.match(/\S+\s*/gu) ?? [unit]) {
      if (word.trim().length > SPEECH_TEXT_LIMIT) {
        throw new Error("A policy text segment is too long to prepare for audio.");
      }
      if (current && current.length + word.length > SPEECH_TEXT_LIMIT) flush();
      current += word;
    }
  }

  flush();
  return chunks;
}

function policySummarySpeechSegments(
  summary: NonNullable<PolicyDetail["summary"]>,
  sourceDisclaimer: string,
): string[] {
  const highlights: [string, string[]][] = [
    ["Coverage noted", summary.important_coverage],
    ["Exclusions noted", summary.important_exclusions],
    ["Conditions noted", summary.important_conditions],
  ];
  const disclaimers = [
    ...new Set([summary.disclaimer, sourceDisclaimer].map((value) => value.trim()).filter(Boolean)),
  ];
  return [
    `Policy summary. ${summary.summary_text}`,
    ...highlights
      .filter(([, items]) => items.length > 0)
      .map(([label, items]) => `${label}. ${items.join(". ")}`),
    ...disclaimers.map((disclaimer) => `Important disclaimer. ${disclaimer}`),
  ];
}

function ErrorNotice({
  error,
  onDismiss,
  noticeRef,
}: {
  error: string;
  onDismiss?: () => void;
  noticeRef?: Ref<HTMLDivElement>;
}) {
  return (
    <div ref={noticeRef} className="notice notice--error" role="alert" tabIndex={-1}>
      <CircleAlert size={18} aria-hidden="true" />
      <span>{error}</span>
      {onDismiss && (
        <button className="icon-button notice__close" onClick={onDismiss} aria-label="Dismiss message">
          <X size={16} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}

function StatusStamp({ children, tone = "ink" }: { children: React.ReactNode; tone?: string }) {
  return <span className={`stamp stamp--${tone}`}>{children}</span>;
}

function TicketCut() {
  return <span className="ticket-cut" aria-hidden="true" />;
}

function SectionHeading({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow: string;
  title: string;
  description?: string;
  action?: React.ReactNode;
}) {
  return (
    <header className="section-heading">
      <div>
        <p className="eyebrow">{eyebrow}</p>
        <h1 className="display-title">{title}</h1>
        {description && <p className="section-heading__description">{description}</p>}
      </div>
      {action && <div className="section-heading__action">{action}</div>}
    </header>
  );
}

function Button({
  children,
  variant = "ink",
  onClick,
  type = "button",
  disabled,
  className,
}: {
  children: React.ReactNode;
  variant?: "ink" | "red" | "paper" | "outline" | "quiet";
  onClick?: () => void;
  type?: "button" | "submit";
  disabled?: boolean;
  className?: string;
}) {
  return (
    <button
      className={cn("button", `button--${variant}`, className)}
      type={type}
      onClick={onClick}
      disabled={disabled}
    >
      {children}
    </button>
  );
}

function App() {
  const [view, setView] = useState<View>("desk");
  const [lastClaimView, setLastClaimView] = useState<ClaimView>("claim");
  const [connection, setConnection] = useState<Connection>("checking");
  const [policies, setPolicies] = useState<PolicyListItem[]>(DEMO_POLICIES);
  const [policyTotal, setPolicyTotal] = useState(DEMO_POLICIES.length);
  const [usingDemoPolicies, setUsingDemoPolicies] = useState(true);
  const [selectedPolicyId, setSelectedPolicyId] = useState<string | null>(null);
  const [policyDetail, setPolicyDetail] = useState<PolicyDetail | null>(null);
  const [detailIsDemo, setDetailIsDemo] = useState(false);
  const [behavior, setBehavior] = useState<BehaviorProfile>(DEMO_BEHAVIOR);
  const [behaviorIsDemo, setBehaviorIsDemo] = useState(true);
  const [recommendations, setRecommendations] = useState<RecommendationRun | null>(null);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadBusy, setUploadBusy] = useState(false);
  const [documentStatus, setDocumentStatus] = useState<DocumentStatus | null>(null);
  const [statusDialog, setStatusDialog] = useState(false);
  const [searchText, setSearchText] = useState("");
  const [profileSaving, setProfileSaving] = useState(false);
  const [recommendationsBusy, setRecommendationsBusy] = useState(false);
  const [audioBusy, setAudioBusy] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioGenerationRef = useRef(0);
  const activeAudioUrlRef = useRef<string | null>(null);
  const cancelAudioRef = useRef<(() => void) | null>(null);
  const errorNoticeRef = useRef<HTMLDivElement | null>(null);

  const loadPolicies = useCallback(async () => {
    try {
      const result = await api.listPolicies();
      setPolicies(result.items);
      setPolicyTotal(result.total);
      setUsingDemoPolicies(false);
      setError("");
      return result.items;
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 0) setConnection("offline");
      setUsingDemoPolicies(true);
      setPolicies(DEMO_POLICIES);
      setPolicyTotal(DEMO_POLICIES.length);
      if (!(reason instanceof ApiError && reason.status === 0)) {
        setError(reason instanceof Error ? reason.message : "Could not load policy register.");
      }
      return DEMO_POLICIES;
    }
  }, []);

  const loadBehavior = useCallback(async () => {
    try {
      const profile = await api.behavior();
      setBehavior(profile);
      setBehaviorIsDemo(profile.profile_source === "synthetic_demo");
    } catch {
      setBehavior(DEMO_BEHAVIOR);
      setBehaviorIsDemo(true);
    }
  }, []);

  useEffect(() => {
    void Promise.all([
      api
        .ready()
        .then((result) => setConnection(result.status === "ok" ? "connected" : "degraded"))
        .catch((reason) =>
          setConnection(reason instanceof ApiError && reason.status > 0 ? "degraded" : "offline"),
        ),
      loadPolicies(),
      loadBehavior(),
    ]);
  }, [loadBehavior, loadPolicies]);

  useEffect(() => {
    if (!toast) return;
    const handle = window.setTimeout(() => setToast(""), 3800);
    return () => window.clearTimeout(handle);
  }, [toast]);

  useEffect(() => {
    if (error) errorNoticeRef.current?.focus();
  }, [error]);

  const openPolicy = async (policyId: string) => {
    setSelectedPolicyId(policyId);
    setView("policies");
    setError("");
    try {
      const result = await api.policy(policyId);
      setPolicyDetail(result);
      setDetailIsDemo(false);
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Could not load policy detail.";
      setError(message);
      setPolicyDetail(DEMO_DETAIL);
      setDetailIsDemo(true);
    }
  };

  const handleUpload = async (file: File, documentName: string) => {
    setUploadBusy(true);
    setError("");
    try {
      const result = await api.uploadPolicy(file, documentName);
      setUploadOpen(false);
      setToast(result.duplicate ? "This file is already in your register." : "Document received. Processing has started.");
      const status = await api.document(result.document_id);
      setDocumentStatus(status);
      setStatusDialog(true);
      if (status.policy_id) {
        setSelectedPolicyId(status.policy_id);
      }
      await loadPolicies();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Upload could not be completed.");
    } finally {
      setUploadBusy(false);
    }
  };

  useEffect(() => {
    if (!documentStatus || !statusDialog || !["uploaded", "extracting", "extracted"].includes(documentStatus.status)) {
      return;
    }
    let active = true;
    const timer = window.setInterval(async () => {
      try {
        const fresh = await api.document(documentStatus.document_id);
        if (active) {
          setDocumentStatus(fresh);
          if (fresh.status === "classified" || fresh.status === "failed") {
            window.clearInterval(timer);
            await loadPolicies();
          }
        }
      } catch {
        // Keep the last known status visible if polling is briefly unavailable.
      }
    }, 1800);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [documentStatus, loadPolicies, statusDialog]);

  const updateBehavior = (field: keyof BehaviorProfile, value: string) => {
    setBehavior((current) => ({
      ...current,
      [field]: field === "profile_source" ? value : Number(value),
    }));
    setBehaviorIsDemo(false);
  };

  const applyBehaviorVoiceDraft = (draft: BehaviorVoiceDraft) => {
    const hasValues = [
      draft.observation_days,
      draft.average_shift_hours,
      draft.night_shift_pct,
      draft.rainy_shift_pct,
      draft.high_risk_area_shift_pct,
      draft.monthly_bandh_exposure,
    ].some((value) => value !== null);
    if (!hasValues) return;

    setBehavior((current) => ({
      ...current,
      observation_days: draft.observation_days ?? current.observation_days,
      average_shift_hours: draft.average_shift_hours ?? current.average_shift_hours,
      night_shift_pct: draft.night_shift_pct ?? current.night_shift_pct,
      rainy_shift_pct: draft.rainy_shift_pct ?? current.rainy_shift_pct,
      high_risk_area_shift_pct:
        draft.high_risk_area_shift_pct ?? current.high_risk_area_shift_pct,
      monthly_bandh_exposure: draft.monthly_bandh_exposure ?? current.monthly_bandh_exposure,
      profile_source: "rider_reported",
    }));
    setBehaviorIsDemo(false);
  };

  const saveBehavior = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setProfileSaving(true);
    setError("");
    const payload = {
      observation_days: behavior.observation_days,
      average_shift_hours: behavior.average_shift_hours,
      night_shift_pct: behavior.night_shift_pct,
      rainy_shift_pct: behavior.rainy_shift_pct,
      high_risk_area_shift_pct: behavior.high_risk_area_shift_pct,
      monthly_bandh_exposure: behavior.monthly_bandh_exposure,
      profile_source: behavior.profile_source,
    };
    try {
      const saved = await api.saveBehavior(payload);
      setBehavior(saved);
      setBehaviorIsDemo(saved.profile_source === "synthetic_demo");
      setToast("Behaviour profile saved.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not save this profile.");
    } finally {
      setProfileSaving(false);
    }
  };

  const makeRecommendations = async () => {
    setRecommendationsBusy(true);
    setError("");
    try {
      const run = await api.recommend(5);
      setRecommendations(run);
      setToast("Your cover comparison is ready.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not generate recommendations.");
      setRecommendations(null);
    } finally {
      setRecommendationsBusy(false);
    }
  };

  const stopAudio = useCallback(() => {
    audioGenerationRef.current += 1;
    cancelAudioRef.current?.();
    cancelAudioRef.current = null;
    setAudioBusy(false);
  }, []);

  useEffect(() => {
    stopAudio();
  }, [selectedPolicyId, stopAudio, view]);

  const speak = useCallback(async (segments: string[], languageCode: string) => {
    stopAudio();
    const generation = audioGenerationRef.current;
    setAudioBusy(true);
    setError("");

    const playUrl = (url: string) =>
      new Promise<void>((resolve, reject) => {
        const audio = audioRef.current;
        if (!audio) {
          URL.revokeObjectURL(url);
          reject(new Error("Audio playback is not available."));
          return;
        }
        let settled = false;
        const finish = (reason?: Error) => {
          if (settled) return;
          settled = true;
          audio.removeEventListener("ended", onEnded);
          audio.removeEventListener("error", onError);
          if (cancelAudioRef.current === cancel) cancelAudioRef.current = null;
          if (activeAudioUrlRef.current === url) activeAudioUrlRef.current = null;
          URL.revokeObjectURL(url);
          if (reason) reject(reason);
          else resolve();
        };
        const onEnded = () => finish();
        const onError = () => finish(new Error("Audio playback failed. Try listening again."));
        const cancel = () => {
          audio.pause();
          audio.removeAttribute("src");
          finish();
        };
        activeAudioUrlRef.current = url;
        cancelAudioRef.current = cancel;
        audio.addEventListener("ended", onEnded, { once: true });
        audio.addEventListener("error", onError, { once: true });
        audio.src = url;
        void audio.play().catch(() => onError());
      });

    try {
      for (const segment of segments) {
        for (const sourceText of splitSpeechText(segment)) {
          if (generation !== audioGenerationRef.current) return;
          const localizedText =
            languageCode === "en-IN"
              ? sourceText
              : (await api.translate(sourceText, "en-IN", languageCode)).translated_text;
          if (generation !== audioGenerationRef.current) return;
          for (const speechText of splitSpeechText(localizedText)) {
            if (generation !== audioGenerationRef.current) return;
            const url = await api.synthesize(speechText, languageCode);
            if (generation !== audioGenerationRef.current) {
              URL.revokeObjectURL(url);
              return;
            }
            await playUrl(url);
          }
        }
      }
    } catch (reason) {
      if (generation === audioGenerationRef.current) {
        setError(reason instanceof Error ? reason.message : "Audio could not be created.");
      }
    } finally {
      if (generation === audioGenerationRef.current) setAudioBusy(false);
    }
  }, [stopAudio]);

  useEffect(
    () => () => {
      audioGenerationRef.current += 1;
      cancelAudioRef.current?.();
      cancelAudioRef.current = null;
      if (activeAudioUrlRef.current) {
        URL.revokeObjectURL(activeAudioUrlRef.current);
        activeAudioUrlRef.current = null;
      }
    },
    [],
  );

  const filteredPolicies = useMemo(() => {
    const query = searchText.trim().toLowerCase();
    if (!query) return policies;
    return policies.filter((policy) =>
      [policy.policy_name, policy.policy_number, policy.insurer_name, policy.status]
        .join(" ")
        .toLowerCase()
        .includes(query),
    );
  }, [policies, searchText]);

  const currentPolicy = policies.find((item) => item.policy_id === selectedPolicyId);

  const navigate = (next: View) => {
    setView(next);
    if (next === "claim" || next === "evidence" || next === "report") {
      setLastClaimView(next);
    }
    setError("");
    if (next === "recommendations") void loadBehavior();
  };
  const isClaimView = view === "claim" || view === "evidence" || view === "report";
  const claimView = isClaimView ? (view as ClaimView) : lastClaimView;

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside className="sidebar" aria-label="Main navigation">
        <button className="brand-lockup" onClick={() => navigate("desk")} aria-label="Assura home">
          <span className="brand-name">ASSURA<span>.</span></span>
        </button>

        <div className="sidebar__rider">
          <span className="avatar">R</span>
          <span><b>Prototype rider</b><small>RIDER ID · {RIDER_ID.slice(0, 8)}</small></span>
        </div>

        <p className="nav-caption">YOUR ACCOUNT</p>
        <nav className="nav-list" aria-label="Policy tools">
          {PRIMARY_NAV.map(({ id, label, icon: Icon }) => (
            <button key={id} className={cn("nav-item", view === id && "is-active")} onClick={() => navigate(id)}>
              <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
              <span>{label}</span>
              {id === "policies" && <span className="nav-count">{policyTotal}</span>}
            </button>
          ))}
        </nav>

        <div className="sidebar__rule"><span>CLAIMGUARD · LIVE WORKFLOW</span><span className="rule-line" /></div>
        <nav className="nav-list" aria-label="Claim preparation">
          {CLAIM_NAV.map(({ id, label, icon: Icon }) => (
            <button key={id} className={cn("nav-item", view === id && "is-active")} onClick={() => navigate(id)}>
              <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
              <span>{label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar__bottom">
          <div className="pilot-mark"><span className="pilot-mark__dot" /> COMPONENT 1 · POLICY DESK</div>
          <p>Policy understanding and claim preparation use the configured Assura API.</p>
        </div>
      </aside>

      <div className="workspace">
        <header className="topbar">
          <div className="breadcrumb"><span>ASSURA</span><ChevronRight size={13} aria-hidden="true" /><strong>{viewLabel(view)}</strong></div>
          <div className="topbar__actions">
            <span className={cn("connection-pill", connection === "connected" ? "connection-pill--up" : "connection-pill--down")}>
              <i />
              {connection === "connected"
                ? "API ready"
                : connection === "degraded"
                  ? "API degraded"
                  : connection === "checking"
                    ? "Checking API"
                    : "API unavailable"}
            </span>
            <span className="topbar__rider"><span className="avatar avatar--small">R</span><span>Rider · {RIDER_ID.slice(0, 8)}</span></span>
          </div>
        </header>

        <main id="main-content" className="main-content">
          {(connection === "offline" || connection === "degraded") && (
            <div className="mode-banner" role="status">
              <Info size={15} aria-hidden="true" />
              <span>
                <b>{connection === "degraded" ? "API degraded." : "API unavailable."}</b>{" "}
                Policy pages may show labelled sample records; claim changes are never simulated.
              </span>
              <span className="mono">{apiOrigin()}</span>
            </div>
          )}
          {error && (
            <ErrorNotice
              error={error}
              noticeRef={errorNoticeRef}
              onDismiss={() => setError("")}
            />
          )}

          {view === "desk" && (
            <Dashboard
              policies={policies}
              policyTotal={policyTotal}
              usingDemo={usingDemoPolicies}
              onNavigate={navigate}
              onOpenPolicy={openPolicy}
              onUpload={() => setUploadOpen(true)}
            />
          )}
          {view === "policies" && (
            <PolicyLibrary
              policies={filteredPolicies}
              searchText={searchText}
              onSearch={setSearchText}
              selectedPolicy={policyDetail}
              selectedPolicySummary={currentPolicy}
              detailIsDemo={detailIsDemo}
              onOpenPolicy={openPolicy}
              onBack={() => {
                setSelectedPolicyId(null);
                setPolicyDetail(null);
              }}
              onUpload={() => setUploadOpen(true)}
              onSpeak={speak}
              onStopAudio={stopAudio}
              audioBusy={audioBusy}
              usingDemo={usingDemoPolicies}
            />
          )}
          {view === "recommendations" && (
            <Recommendations
              behavior={behavior}
              behaviorIsDemo={behaviorIsDemo}
              run={recommendations}
              onBehaviorChange={updateBehavior}
              onApplyBehaviorDraft={applyBehaviorVoiceDraft}
              onSaveBehavior={saveBehavior}
              onRecommend={makeRecommendations}
              profileSaving={profileSaving}
              recommendationsBusy={recommendationsBusy}
            />
          )}
          <div className="claim-workflow-host" hidden={!isClaimView}>
            <ClaimWorkflow
              view={claimView}
              active={isClaimView}
              onNavigate={navigate}
              onError={setError}
              onToast={setToast}
            />
          </div>
        </main>
        <footer className="workspace-footer">
          <span>ASSURA · POLICY UNDERSTANDING & CLAIM PREPARATION</span>
          <span>Assura does not submit claims to insurers or decide coverage.</span>
        </footer>
      </div>

      <nav className="mobile-nav" aria-label="Mobile navigation">
        {[...PRIMARY_NAV.slice(0, 2), { id: "recommendations" as View, label: "Cover options", icon: Sparkles }, { id: "claim" as View, label: "ClaimGuard", icon: ShieldAlert }].map(({ id, label, icon: Icon }) => (
          <button key={id} className={cn(view === id && "is-active")} onClick={() => navigate(id)}>
            <Icon size={20} aria-hidden="true" /><span>{label}</span>
          </button>
        ))}
      </nav>

      {uploadOpen && (
        <UploadDialog
          busy={uploadBusy}
          onClose={() => setUploadOpen(false)}
          onUpload={handleUpload}
        />
      )}
      {statusDialog && documentStatus && (
        <StatusDialog
          status={documentStatus}
          onClose={() => setStatusDialog(false)}
          onRetry={async () => {
            try {
              await api.retryDocument(documentStatus.document_id);
              setDocumentStatus({ ...documentStatus, status: "uploaded", processing_error: null });
              setToast("Processing has been queued again.");
            } catch (reason) {
              setError(reason instanceof Error ? reason.message : "Could not retry this document.");
            }
          }}
          onOpenPolicy={(id) => {
            setStatusDialog(false);
            void openPolicy(id);
          }}
        />
      )}
      {toast && <div className="toast" role="status"><Check size={17} aria-hidden="true" />{toast}</div>}
      <audio ref={audioRef} className="visually-hidden" />
    </div>
  );
}

function viewLabel(view: View) {
  const labels: Record<View, string> = {
    desk: "Dashboard",
    policies: "My policies",
    recommendations: "Cover options",
    claim: "ClaimGuard",
    evidence: "Evidence",
    report: "Reports",
  };
  return labels[view];
}

function Dashboard({
  policies,
  policyTotal,
  usingDemo,
  onNavigate,
  onOpenPolicy,
  onUpload,
}: {
  policies: PolicyListItem[];
  policyTotal: number;
  usingDemo: boolean;
  onNavigate: (view: View) => void;
  onOpenPolicy: (id: string) => void;
  onUpload: () => void;
}) {
  const documentsOnPage = policies.reduce((sum, policy) => sum + policy.document_count, 0);
  const clausesOnPage = policies.reduce((sum, policy) => sum + policy.clause_count, 0);
  return (
    <div className="page page--desk">
      {usingDemo && <div className="sample-label"><span /> SYNTHETIC FALLBACK RECORDS · NOT LIVE RIDER DATA</div>}
      <section className="hero-desk poster-hero">
        <div className="hero-desk__copy">
          <p className="hero-kicker"><span className="tiny-rule" /> THE PEOPLE'S INSURANCE DESK</p>
          <h1>Insurance<br />should be<br /><em>understood.</em></h1>
          <p className="hero-deck">You do the work. We’ll help with the fine print — using the policy documents you provide.</p>
          <div className="hero-desk__actions">
            <Button variant="red" onClick={onUpload}><Upload size={16} aria-hidden="true" /> Add a policy</Button>
            <button className="text-button text-button--light" onClick={() => onNavigate("policies")}>Open my policies <ArrowRight size={16} aria-hidden="true" /></button>
          </div>
        </div>
        <figure className="hero-rider">
          <img src={scooterRider} alt="Illustration of a delivery rider on a scooter" />
          <figcaption className="mono">POLICY TERMS · SOURCE CITED</figcaption>
        </figure>
        <div className="hero-claim">
          <span className="hero-claim__index mono">CLAIMGUARD / COMPONENT 2</span>
          <h2>Something<br />happened?</h2>
          <p>Prepare an incident record, organize evidence, and review a source-cited readiness report.</p>
          <Button variant="ink" onClick={() => onNavigate("claim")}>Start claim preparation <ArrowRight size={16} aria-hidden="true" /></Button>
          <StatusStamp tone="green">CONNECTED WORKFLOW</StatusStamp>
        </div>
      </section>

      <section className="metric-register" aria-label="Policy register overview">
        <div className="metric-cell">
          <span className="metric-index">01 / POLICIES</span><strong>{policyTotal.toString().padStart(2, "0")}</strong>
          <span>{usingDemo ? "sample policy records" : "policy records"}</span>
        </div>
        <div className="metric-cell">
          <span className="metric-index">02 / DOCUMENTS</span><strong>{documentsOnPage.toString().padStart(2, "0")}</strong>
          <span>in the loaded register</span>
        </div>
        <div className="metric-cell">
          <span className="metric-index">03 / CLAUSES</span><strong>{clausesOnPage.toString().padStart(2, "0")}</strong>
          <span>with source references</span>
        </div>
        <div className="metric-cell metric-cell--action">
          <span className="metric-index">DOCUMENT INTAKE</span>
          <Button variant="red" onClick={onUpload}><Plus size={17} aria-hidden="true" /> Upload policy</Button>
        </div>
      </section>

      <div className="dashboard-grid dashboard-grid--reference">
        <section className="paper-section">
          <div className="section-label-row"><div><p className="eyebrow">COMPONENT 1 / POLICY UNDERSTANDING</p><h2 className="serif-heading">Your policy register</h2></div><button className="text-button" onClick={() => onNavigate("policies")}>View all <ArrowRight size={15} aria-hidden="true" /></button></div>
          {policies.length ? (
            <div className="ticket-list ticket-list--compact">
              {policies.slice(0, 3).map((policy, index) => (
                <PolicyTicket key={policy.policy_id} policy={policy} number={index + 1} onClick={() => onOpenPolicy(policy.policy_id)} />
              ))}
            </div>
          ) : (
            <EmptyRegister onUpload={onUpload} />
          )}
        </section>
        <section className="claim-overview">
          <div className="section-label-row"><div><p className="eyebrow">COMPONENT 2 / CLAIM PREPARATION</p><h2 className="serif-heading">ClaimGuard flow</h2></div><StatusStamp tone="green">CONNECTED</StatusStamp></div>
          <ol className="claim-overview__steps">
            <li><b>01</b><span>Describe an incident by text or voice</span></li>
            <li><b>02</b><span>Collect evidence and show what is missing</span></li>
            <li><b>03</b><span>Compare rider-owned policies and cite terms</span></li>
            <li><b>04</b><span>Review a versioned readiness report</span></li>
            <li><b>05</b><span>Log a claim package locally in Assura</span></li>
          </ol>
          <p className="claim-overview__notice"><Info size={15} aria-hidden="true" /> Claims are prepared and logged locally in Assura; they are not sent to an insurer.</p>
          <Button variant="outline" onClick={() => onNavigate("claim")}>Open ClaimGuard <ArrowRight size={16} aria-hidden="true" /></Button>
        </section>
      </div>

      <section className="coverage-banner">
        <div><p className="eyebrow">POLICY TERMS · PLAIN LANGUAGE · SOURCE REFERENCES</p><h2>Know your coverage.</h2></div>
        <p>Review policy summaries and the nine documented clause categories. “Not found” does not mean “not covered.”</p>
        <Button variant="paper" onClick={() => onNavigate("policies")}>View policy details <ArrowRight size={16} aria-hidden="true" /></Button>
      </section>
    </div>
  );
}

function PolicyTicket({
  policy,
  number,
  onClick,
}: {
  policy: PolicyListItem;
  number: number;
  onClick: () => void;
}) {
  return (
    <button className="policy-ticket" onClick={onClick}>
      <div className="policy-ticket__index"><span>INDEX</span><b>{String(number).padStart(2, "0")}</b></div>
      <TicketCut />
      <div className="policy-ticket__main">
        <div className="policy-ticket__top"><span className="mono">{policy.policy_number}</span><StatusStamp tone={policy.status === "active" ? "green" : "yellow"}>{policy.status.replace("_", " ")}</StatusStamp></div>
        <h3>{policy.policy_name}</h3>
        <p>{policy.insurer_name}</p>
        <p className="policy-ticket__summary">{policy.summary_preview || `${policy.document_count} document${policy.document_count === 1 ? "" : "s"} · ${policy.clause_count} source-linked clauses`}</p>
        <div className="policy-ticket__meta"><span>HOLDER · {policy.policyholder_name || "Not identified"}</span><span>{policy.categories_found}/{policy.categories_total} TOPICS FOUND</span></div>
        <div className="policy-ticket__meta"><span>VALID {formatDate(policy.start_date)} — {formatDate(policy.end_date)}</span><span>{policy.document_count} DOCUMENT{policy.document_count === 1 ? "" : "S"} · {policy.clause_count} CLAUSES</span></div>
      </div>
      <ChevronRight className="policy-ticket__arrow" size={20} aria-hidden="true" />
    </button>
  );
}

function EmptyRegister({ onUpload }: { onUpload: () => void }) {
  return (
    <div className="empty-register">
      <FilePlus2 size={26} strokeWidth={1.5} aria-hidden="true" />
      <h3>Your register starts with a document.</h3>
      <p>Add a policy PDF, DOCX, JPG or PNG. Assura will keep page references beside what it finds.</p>
      <Button variant="ink" onClick={onUpload}><Upload size={16} aria-hidden="true" /> Add a policy file</Button>
    </div>
  );
}

function PolicyLibrary({
  policies,
  searchText,
  onSearch,
  selectedPolicy,
  selectedPolicySummary,
  detailIsDemo,
  onOpenPolicy,
  onBack,
  onUpload,
  onSpeak,
  onStopAudio,
  audioBusy,
  usingDemo,
}: {
  policies: PolicyListItem[];
  searchText: string;
  onSearch: (query: string) => void;
  selectedPolicy: PolicyDetail | null;
  selectedPolicySummary?: PolicyListItem;
  detailIsDemo: boolean;
  onOpenPolicy: (id: string) => void;
  onBack: () => void;
  onUpload: () => void;
  onSpeak: (segments: string[], languageCode: string) => void;
  onStopAudio: () => void;
  audioBusy: boolean;
  usingDemo: boolean;
}) {
  const [activeGroup, setActiveGroup] = useState("all");
  const [listeningLanguage, setListeningLanguage] = useState("en-IN");
  const [outputLanguages, setOutputLanguages] = useState<VoiceLanguage[]>([
    ENGLISH_SPEECH_LANGUAGE,
  ]);
  const [languageCatalogError, setLanguageCatalogError] = useState("");

  useEffect(() => {
    let active = true;
    void api.voiceLanguages().then(
      (catalog) => {
        if (!active) return;
        const available = catalog.languages.filter(
          (language) =>
            language.speech_output && (language.code === "en-IN" || language.translation),
        );
        const options =
          available.length > 0
            ? available
          : [ENGLISH_SPEECH_LANGUAGE];
        setOutputLanguages(options);
        setListeningLanguage((current) =>
          options.some((language) => language.code === current)
            ? current
            : options.find((language) => language.code === "en-IN")?.code ??
              options[0].code,
        );
      },
      () => {
        if (!active) return;
        setOutputLanguages([ENGLISH_SPEECH_LANGUAGE]);
        setListeningLanguage("en-IN");
        setLanguageCatalogError("Language options could not load; English listening remains available.");
      },
    );
    return () => {
      active = false;
    };
  }, []);

  const languageSelector = (
    <label className="policy-audio-language">
      <span>Listen in</span>
      <select
        aria-label="Policy listening language"
        onChange={(event) => {
          onStopAudio();
          setListeningLanguage(event.target.value);
        }}
        value={listeningLanguage}
      >
        {outputLanguages.map((language) => (
          <option key={language.code} value={language.code}>
            {language.label}
          </option>
        ))}
      </select>
    </label>
  );
  const listeningLanguageLabel =
    outputLanguages.find((language) => language.code === listeningLanguage)?.label ??
    listeningLanguage;
  const policyAudioNotice = (
    <p className="policy-audio-notice">
      For regional audio, selected plain-language text is sent to Sarvam Translate and
      text-to-speech. Original policy wording and citations stay unchanged.
      {listeningLanguage !== "en-IN" && <span> AI-translated audio · {listeningLanguageLabel}</span>}
    </p>
  );
  const audioStatus = audioBusy ? (
    <span className="visually-hidden" role="status" aria-live="polite">
      Policy audio is preparing or playing in {listeningLanguageLabel}. Use Stop audio to cancel.
    </span>
  ) : null;

  if (selectedPolicy) {
    const groups = [
      { id: "all", label: "All terms" },
      ...selectedPolicy.category_status.map(({ category, label }) => ({ id: category, label })),
    ];
    const visibleClauses = selectedPolicy.clauses.filter((clause) =>
      activeGroup === "all" ? true : clause.category === activeGroup,
    );
    return (
      <div className="page page--policy-detail">
        <button className="back-link" onClick={onBack}><ArrowLeft size={16} aria-hidden="true" /> Back to policy register</button>
        <div className="detail-topline">
          <p className="eyebrow">POLICY FILE / SOURCE RECORD</p>
          <span className="mono">FILE ID · {selectedPolicy.policy_id.slice(0, 8).toUpperCase()}</span>
        </div>
        {detailIsDemo && <div className="sample-label"><span /> SAMPLE POLICY DETAIL · NOT LIVE RIDER DATA</div>}
        <section className="policy-cover">
          <div className="policy-cover__left">
            <div className="policy-cover__stamp"><span>POLICY</span><b>{selectedPolicy.status.replace("_", " ")}</b></div>
            <span className="mono">{selectedPolicy.policy_number}</span>
            <h1>{selectedPolicy.policy_name}</h1>
            <p>{selectedPolicy.insurer_name}</p>
          </div>
          <div className="policy-cover__right">
            <div><span>POLICYHOLDER</span><b>{selectedPolicy.policyholder_name}</b></div>
            <div><span>VALID FROM</span><b>{formatDate(selectedPolicy.start_date)}</b></div>
            <div><span>VALID UNTIL</span><b>{formatDate(selectedPolicy.end_date)}</b></div>
            <div><span>PREMIUM</span><b>{formatMoney(selectedPolicy.premium_amount_inr)}</b></div>
          </div>
        </section>

        {selectedPolicy.summary && (
          <section className="summary-sheet">
            <div className="summary-sheet__heading">
              <p className="eyebrow">PLAIN-LANGUAGE SUMMARY / GENERATED FROM PROVIDED CLAUSES</p>
              <div className="policy-audio-controls">
                {languageSelector}
                <button
                  aria-label={`Listen to policy summary in ${listeningLanguageLabel}`}
                  className="sound-button"
                  disabled={audioBusy}
                  onClick={() =>
                    onSpeak(
                      policySummarySpeechSegments(selectedPolicy.summary!, selectedPolicy.disclaimer),
                      listeningLanguage,
                    )
                  }
                >
                  <Volume2 size={16} aria-hidden="true" />
                  {audioBusy ? "Preparing…" : "Listen"}
                </button>
                {audioBusy && (
                  <button className="sound-button sound-button--stop" onClick={onStopAudio}>
                    Stop audio
                  </button>
                )}
                {audioStatus}
              </div>
            </div>
            {policyAudioNotice}
            {languageCatalogError && <p className="policy-audio-warning" role="status">{languageCatalogError}</p>}
            <p className="summary-sheet__text">{selectedPolicy.summary.summary_text}</p>
            <p className="summary-sheet__meta mono">GENERATED {formatDate(selectedPolicy.summary.generated_at)} · {selectedPolicy.summary.model_provider}{selectedPolicy.summary.model_name ? ` / ${selectedPolicy.summary.model_name}` : ""}</p>
            {(selectedPolicy.summary.important_coverage.length > 0 || selectedPolicy.summary.important_exclusions.length > 0 || selectedPolicy.summary.important_conditions.length > 0) && (
              <div className="summary-highlights">
                {([
                  ["Coverage noted", selectedPolicy.summary.important_coverage],
                  ["Exclusions noted", selectedPolicy.summary.important_exclusions],
                  ["Conditions noted", selectedPolicy.summary.important_conditions],
                ] as const).filter(([, items]) => items.length > 0).map(([label, items]) => (
                  <div key={label}><b>{label}</b><ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul></div>
                ))}
              </div>
            )}
            <p className="summary-sheet__disclaimer"><Info size={14} aria-hidden="true" /> {selectedPolicy.summary.disclaimer || "AI-generated explanation. Verify every detail against your original policy."}</p>
          </section>
        )}

        <section className="category-register">
          <div className="section-label-row"><div><p className="eyebrow">NINE TOPIC CHECK / {selectedPolicy.category_status.filter((item) => item.found_in_documents).length} FOUND</p><h2 className="serif-heading">What the documents say</h2></div><span className="mono category-register__note">NOT FOUND ≠ NOT COVERED</span></div>
          <div className="category-grid">
            {selectedPolicy.category_status.map((item, index) => (
              <button
                key={item.category}
                className={cn("category-row", item.found_in_documents && "category-row--found", activeGroup === item.category && "category-row--selected")}
                onClick={() => {
                  setActiveGroup(activeGroup === item.category ? "all" : item.category);
                }}
              >
                <span className="category-row__n">{String(index + 1).padStart(2, "0")}</span>
                <span className="category-row__content"><b>{item.label}</b><small>{item.found_in_documents ? item.status_note : "Not found in provided documents"}</small></span>
                <span className={cn("category-state", item.found_in_documents ? "category-state--found" : "category-state--missing")}>{item.found_in_documents ? `${item.clause_count} CLAUSE${item.clause_count === 1 ? "" : "S"}` : "NOT FOUND"}</span>
              </button>
            ))}
          </div>
        </section>

        <section className="clauses-section">
          <div className="section-label-row">
            <div><p className="eyebrow">DOCUMENT REGISTER / PAGE CITATIONS</p><h2 className="serif-heading">Original words, clearly cited</h2></div>
            {!selectedPolicy.summary && (
              <div className="policy-audio-controls policy-audio-controls--clauses">
                {languageSelector}
                {audioBusy && <button className="sound-button sound-button--stop" onClick={onStopAudio}>Stop audio</button>}
                {audioStatus}
              </div>
            )}
          </div>
          {!selectedPolicy.summary && (
            <>
              {policyAudioNotice}
              {languageCatalogError && <p className="policy-audio-warning" role="status">{languageCatalogError}</p>}
            </>
          )}
          <div className="filter-tabs" role="tablist" aria-label="Filter clauses by type">
            {groups.map((group) => (
              <button role="tab" aria-selected={activeGroup === group.id} key={group.id} className={cn(activeGroup === group.id && "is-active")} onClick={() => setActiveGroup(group.id)}>{group.label}</button>
            ))}
          </div>
          {visibleClauses.length ? (
            <div className="clause-list">
              {visibleClauses.map((clause, index) => (
                <article className="clause-slip" key={clause.clause_id}>
                  <div className="clause-slip__index"><span>EXTRACT</span><b>{String(index + 1).padStart(2, "0")}</b><span>PAGE {String(clause.source.page_number).padStart(2, "0")}</span></div>
                  <div className="clause-slip__body">
                    <div className="clause-slip__meta"><span className="eyebrow">{clause.category.replaceAll("_", " ")}</span><span className="mono">{clause.source.document_name} / P.{clause.source.page_number} / {clause.source.extraction_method.replaceAll("_", " ")}{clause.source.extraction_confidence == null ? "" : ` / ${(clause.source.extraction_confidence * 100).toFixed(0)}% CONFIDENCE`}</span></div>
                    <blockquote>“{clause.original_text}”</blockquote>
                    <div className="explanation-note">
                      <div className="explanation-note__heading">
                        <span>IN PLAIN WORDS</span>
                        <div>
                          <button
                            aria-label={`Listen to ${clause.category.replaceAll("_", " ")} explanation in ${listeningLanguageLabel}`}
                            className="sound-button sound-button--small"
                            disabled={audioBusy}
                            onClick={() =>
                              onSpeak(
                                [
                                  `${clause.category.replaceAll("_", " ")}. Page ${clause.source.page_number}. ${clause.simplified_explanation}`,
                                ],
                                listeningLanguage,
                              )
                            }
                          >
                            <Volume2 size={14} aria-hidden="true" />
                            Listen
                          </button>
                          {audioBusy && (
                            <button className="sound-button sound-button--stop" onClick={onStopAudio}>
                              Stop
                            </button>
                          )}
                        </div>
                      </div>
                      <p>{clause.simplified_explanation}</p>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <div className="not-found-note"><Info size={17} aria-hidden="true" /><span>No extracted clause for this topic in the provided pages. This does not mean the full policy excludes it.</span></div>
          )}
          <p className="source-disclaimer"><Info size={14} aria-hidden="true" /> {selectedPolicy.disclaimer || "The source citation points to an uploaded page. Confirm important terms in the original policy."}</p>
        </section>
        <section className="document-strip">
          <div><p className="eyebrow">SOURCE DOCUMENTS</p><h2 className="serif-heading">The pages behind this file</h2></div>
          <div className="document-strip__list">
            {selectedPolicy.documents.map((document) => (
              <div className="document-chip" key={document.document_id}><FileText size={18} aria-hidden="true" /><div><b>{document.document_name}</b><small>{document.original_filename} · {document.detected_format.toUpperCase()} · ADDED {formatDate(document.uploaded_at)}</small></div><StatusStamp tone={document.status === "classified" ? "green" : document.status === "failed" ? "red" : "yellow"}>{document.status}</StatusStamp></div>
            ))}
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="page page--library">
      <SectionHeading eyebrow="DOCUMENT ARCHIVE / INDEX 01" title="Policy register" description="A clear record of the policies you have added. Open a file to see source pages and what was — or was not — found." action={<Button variant="red" onClick={onUpload}><Plus size={17} aria-hidden="true" /> Add policy</Button>} />
      {usingDemo && <div className="sample-label"><span /> SAMPLE REGISTER · NOT LIVE RIDER DATA</div>}
      <div className="archive-tools">
        <label className="search-field"><Search size={17} aria-hidden="true" /><span className="visually-hidden">Search policy records</span><input value={searchText} onChange={(event) => onSearch(event.target.value)} placeholder="Search insurer, policy or file number" /></label>
        <span className="mono">{policies.length.toString().padStart(2, "0")} RECORDS / SORTED BY MOST RECENT</span>
      </div>
      {policies.length ? (
        <div className="ticket-list">
          {policies.map((policy, index) => <PolicyTicket key={policy.policy_id} policy={policy} number={index + 1} onClick={() => onOpenPolicy(policy.policy_id)} />)}
        </div>
      ) : (
        <EmptyRegister onUpload={onUpload} />
      )}
      <div className="archive-footnote"><Info size={15} aria-hidden="true" /><span>Information is shown only when found in the documents. “Not found” is not a coverage decision.</span></div>
      {selectedPolicySummary && <span className="visually-hidden">Selected policy {selectedPolicySummary.policy_name}</span>}
    </div>
  );
}

const behaviorVoiceFieldLabels: Record<string, string> = {
  observation_days: "Observation window",
  average_shift_hours: "Average shift",
  night_shift_pct: "Night shifts",
  rainy_shift_pct: "Rainy shifts",
  high_risk_area_shift_pct: "High-risk area shifts",
  monthly_bandh_exposure: "Bandh exposure",
};

function voiceFillErrorMessage(reason: unknown) {
  if (reason instanceof DOMException && ["NotAllowedError", "SecurityError"].includes(reason.name)) {
    return "Microphone access was denied. Allow microphone access in your browser settings, then try again or fill the fields manually.";
  }
  if (reason instanceof DOMException && reason.name === "NotFoundError") {
    return "No microphone was found. Connect a microphone, then retry or fill the fields manually.";
  }
  if (reason instanceof DOMException && reason.name === "NotReadableError") {
    return "The microphone is busy in another app. Close that app, then retry or fill the fields manually.";
  }
  if (reason instanceof ApiError) {
    return `${reason.message} Your form entries are unchanged; you can retry or fill them manually.`;
  }
  if (reason instanceof Error && reason.message === "microphone_unavailable") {
    return "This browser cannot record audio here. Use the form fields instead.";
  }
  if (reason instanceof Error && reason.message.startsWith("No speech was detected")) {
    return reason.message;
  }
  return "Could not prepare a voice draft. Your form entries are unchanged; try again or fill them manually.";
}

function BehaviorVoiceFill({
  onApplyDraft,
}: {
  onApplyDraft: (draft: BehaviorVoiceDraft) => void;
}) {
  const [languages, setLanguages] = useState<VoiceLanguage[]>([]);
  const [languageCode, setLanguageCode] = useState("en-IN");
  const [status, setStatus] = useState<
    "idle" | "recording" | "transcribing" | "extracting" | "review"
  >("idle");
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [error, setError] = useState("");
  const [transcript, setTranscript] = useState("");
  const [draft, setDraft] = useState<BehaviorVoiceDraft | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const cancelledRef = useRef(false);
  const mountedRef = useRef(true);
  const autoStopTimerRef = useRef<number | null>(null);
  const elapsedTimerRef = useRef<number | null>(null);

  const clearRecordingTimers = useCallback(() => {
    if (autoStopTimerRef.current !== null) {
      window.clearTimeout(autoStopTimerRef.current);
      autoStopTimerRef.current = null;
    }
    if (elapsedTimerRef.current !== null) {
      window.clearInterval(elapsedTimerRef.current);
      elapsedTimerRef.current = null;
    }
  }, []);

  const releaseStream = useCallback(() => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }, []);

  useEffect(() => {
    let active = true;
    mountedRef.current = true;
    api
      .voiceLanguages()
      .then((catalog) => {
        if (!active) return;
        const supported = catalog.languages.filter((language) => language.speech_input);
        setLanguages(supported);
        if (!supported.some((language) => language.code === "en-IN")) {
          setLanguageCode(supported[0]?.code ?? "");
        }
      })
      .catch(() => {
        if (active) {
          setError("Language options could not be loaded. Refresh the page or use the manual fields.");
        }
      });

    return () => {
      active = false;
      mountedRef.current = false;
      cancelledRef.current = true;
      clearRecordingTimers();
      if (recorderRef.current?.state === "recording") recorderRef.current.stop();
      releaseStream();
    };
  }, [clearRecordingTimers, releaseStream]);

  const stopRecording = useCallback(() => {
    clearRecordingTimers();
    const recorder = recorderRef.current;
    if (recorder?.state === "recording") {
      setStatus("transcribing");
      recorder.stop();
    }
  }, [clearRecordingTimers]);

  const startRecording = async () => {
    setError("");
    setTranscript("");
    setDraft(null);
    setElapsedSeconds(0);
    cancelledRef.current = false;
    if (
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setError(voiceFillErrorMessage(new Error("microphone_unavailable")));
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mountedRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      chunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      recorderRef.current = recorder;
      const recordingLanguage = languageCode;
      const startedAt = Date.now();
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onerror = () => {
        cancelledRef.current = true;
        clearRecordingTimers();
        releaseStream();
        if (mountedRef.current) {
          setError("Recording stopped unexpectedly. Try again or fill the fields manually.");
          setStatus("idle");
        }
        if (recorder.state === "recording") recorder.stop();
      };
      recorder.onstop = () => {
        releaseStream();
        recorderRef.current = null;
        if (cancelledRef.current || !mountedRef.current) {
          chunksRef.current = [];
          if (mountedRef.current) setStatus("idle");
          return;
        }
        const recordedType = recorder.mimeType || "audio/webm";
        const mediaType = recordedType.split(";")[0];
        const audio = new Blob(chunksRef.current, { type: mediaType });
        chunksRef.current = [];
        if (!audio.size) {
          setError("No audio was captured. Check your microphone and record again.");
          setStatus("idle");
          return;
        }
        const extension =
          mediaType === "audio/mp4" ? "m4a" : mediaType === "audio/ogg" ? "ogg" : "webm";
        const file = new File([audio], `behavior-recording.${extension}`, {
          type: mediaType,
        });
        void (async () => {
          try {
            const result = await api.transcribe(file, recordingLanguage);
            if (!mountedRef.current) return;
            if (!result.text.trim()) {
              throw new Error("No speech was detected. Try speaking clearly and record again.");
            }
            setTranscript(result.text);
            setStatus("extracting");
            const extracted = await api.extractBehaviorDraft(
              result.text,
              recordingLanguage,
            );
            if (!mountedRef.current) return;
            setDraft(extracted);
            onApplyDraft(extracted);
            setStatus("review");
          } catch (reason) {
            if (mountedRef.current) {
              setError(voiceFillErrorMessage(reason));
              setStatus("idle");
            }
          }
        })();
      };
      recorder.start();
      setStatus("recording");
      autoStopTimerRef.current = window.setTimeout(stopRecording, 30_000);
      elapsedTimerRef.current = window.setInterval(() => {
        setElapsedSeconds(Math.min(30, Math.floor((Date.now() - startedAt) / 1000)));
      }, 250);
    } catch (reason) {
      recorderRef.current = null;
      releaseStream();
      if (mountedRef.current) {
        setError(voiceFillErrorMessage(reason));
        setStatus("idle");
      }
    }
  };

  const cancelRecording = () => {
    cancelledRef.current = true;
    clearRecordingTimers();
    chunksRef.current = [];
    const recorder = recorderRef.current;
    if (recorder?.state === "recording") {
      recorder.stop();
    } else {
      releaseStream();
      setStatus("idle");
    }
  };

  const busy = status === "transcribing" || status === "extracting";
  const missingLabels =
    draft?.missing_fields.map((field) => behaviorVoiceFieldLabels[field] ?? field) ?? [];
  const draftRows = draft
    ? [
        ["observation_days", "Observation window", draft.observation_days, "days"],
        ["average_shift_hours", "Average shift", draft.average_shift_hours, "hours/day"],
        ["night_shift_pct", "Night shifts", draft.night_shift_pct, "%"],
        ["rainy_shift_pct", "Rainy shifts", draft.rainy_shift_pct, "%"],
        [
          "high_risk_area_shift_pct",
          "High-risk area shifts",
          draft.high_risk_area_shift_pct,
          "%",
        ],
        ["monthly_bandh_exposure", "Bandh exposure", draft.monthly_bandh_exposure, "days/month"],
      ]
    : [];

  return (
    <section className="voice-fill" aria-labelledby="voice-fill-heading" aria-busy={busy}>
      <div className="voice-fill__heading">
        <div>
          <p className="eyebrow">OPTIONAL / VOICE INPUT</p>
          <h3 id="voice-fill-heading">Fill from a short recording</h3>
        </div>
        <Mic size={19} aria-hidden="true" />
      </div>
      <p className="voice-fill__disclosure">
        Audio is sent to Sarvam for transcription; regional-language transcripts are sent to
        Sarvam Translate. Assura does not save either; provider processing policies may apply.
      </p>
      <div className="voice-fill__controls">
        <label className="field">
          <span>Input language</span>
          <select
            value={languageCode}
            onChange={(event) => setLanguageCode(event.target.value)}
            disabled={status === "recording" || busy || languages.length === 0}
          >
            {languages.map((language) => (
              <option key={language.code} value={language.code}>
                {language.label}
              </option>
            ))}
          </select>
        </label>
        {status === "recording" ? (
          <div className="voice-fill__actions">
            <Button variant="red" type="button" onClick={stopRecording}>
              <Square size={15} aria-hidden="true" /> Stop and prepare draft
            </Button>
            <Button variant="quiet" type="button" onClick={cancelRecording}>
              Cancel recording
            </Button>
          </div>
        ) : (
          <Button
            variant="ink"
            type="button"
            onClick={startRecording}
            disabled={languages.length === 0 || busy}
          >
            <Mic size={16} aria-hidden="true" />
            {status === "review" ? "Record again" : "Start voice fill"}
          </Button>
        )}
      </div>
      <p className="voice-fill__status" aria-live="polite">
        {status === "recording" && `Listening · ${elapsedSeconds}s / 30s. Stops automatically.`}
        {status === "transcribing" && "Sending audio for transcription…"}
        {status === "extracting" && "Preparing a draft with local Ollama…"}
        {status === "review" &&
          (missingLabels.length
            ? `Draft added to the form. No value extracted for ${missingLabels.join(", ")}; existing entries were left unchanged.`
            : "Draft added to the form. Review the values before saving.")}
        {status === "idle" && languages.length > 0 && "Recording stops after 30 seconds."}
        {status === "idle" && languages.length === 0 && !error && "Loading language options…"}
      </p>
      {error && (
        <p className="voice-fill__error" role="alert">
          {error}
        </p>
      )}
      {transcript && (
        <div className="voice-fill__transcript">
          <h4>Transcript to review</h4>
          <p>{transcript}</p>
        </div>
      )}
      {draft && (
        <div className="voice-fill__draft">
          <h4>Extracted draft</h4>
          <dl>
            {draftRows.map(([key, label, value, unit]) => (
              <div key={key}>
                <dt>{label}</dt>
                <dd>{value === null ? "Not extracted" : `${value} ${unit}`}</dd>
              </div>
            ))}
          </dl>
          <p>Review and edit the form above. Nothing is saved until you choose Save profile.</p>
        </div>
      )}
    </section>
  );
}

function Recommendations({
  behavior,
  behaviorIsDemo,
  run,
  onBehaviorChange,
  onApplyBehaviorDraft,
  onSaveBehavior,
  onRecommend,
  profileSaving,
  recommendationsBusy,
}: {
  behavior: BehaviorProfile;
  behaviorIsDemo: boolean;
  run: RecommendationRun | null;
  onBehaviorChange: (field: keyof BehaviorProfile, value: string) => void;
  onApplyBehaviorDraft: (draft: BehaviorVoiceDraft) => void;
  onSaveBehavior: (event: FormEvent<HTMLFormElement>) => void;
  onRecommend: () => void;
  profileSaving: boolean;
  recommendationsBusy: boolean;
}) {
  return (
    <div className="page page--recommendations">
      <SectionHeading eyebrow="COMPARISON DESK / COMPONENT 1" title="Cover options" description="Compare active catalogue products against a work profile and the coverage in your own policy register." />
      <div className="recommendation-warning"><Info size={17} aria-hidden="true" /><p>Catalogue prices and any claim-rate figures are synthetic demo data. Rankings are preparation aids, not insurer terms or approval predictions.</p></div>

      <div className="recommendations-layout">
        <form className="profile-sheet" onSubmit={onSaveBehavior}>
          <div className="profile-sheet__header"><span className="mono">INPUT CARD / 01</span><h2 className="serif-heading">Your working pattern</h2><p>Use a rider-reported or consented profile. Assura does not infer or silently replace these details.</p></div>
          {behaviorIsDemo && <div className="sample-label"><span /> DEMO PROFILE · EDIT AND SAVE TO API</div>}
          {behavior.data_notice && <p className="profile-data-notice"><Info size={14} aria-hidden="true" />{behavior.data_notice}</p>}
          <BehaviorVoiceFill onApplyDraft={onApplyBehaviorDraft} />
          <div className="profile-fields">
            <label className="field"><span>Observation window <small>DAYS</small></span><input type="number" min="0" max="3650" value={behavior.observation_days} onChange={(event) => onBehaviorChange("observation_days", event.target.value)} required /></label>
            <label className="field"><span>Average shift <small>HOURS / DAY</small></span><input type="number" min="0" max="24" step="0.25" value={behavior.average_shift_hours} onChange={(event) => onBehaviorChange("average_shift_hours", event.target.value)} required /></label>
            <PercentField label="Night shifts" value={behavior.night_shift_pct} onChange={(value) => onBehaviorChange("night_shift_pct", value)} />
            <PercentField label="Rainy shifts" value={behavior.rainy_shift_pct} onChange={(value) => onBehaviorChange("rainy_shift_pct", value)} />
            <PercentField label="High-risk area shifts" value={behavior.high_risk_area_shift_pct} onChange={(value) => onBehaviorChange("high_risk_area_shift_pct", value)} />
            <label className="field"><span>Bandh exposure <small>DAYS / MONTH</small></span><input type="number" min="0" max="31" value={behavior.monthly_bandh_exposure} onChange={(event) => onBehaviorChange("monthly_bandh_exposure", event.target.value)} required /></label>
            <label className="field field--wide"><span>Profile source</span><select value={behavior.profile_source} onChange={(event) => onBehaviorChange("profile_source", event.target.value)}><option value="rider_reported">Rider reported</option><option value="partner_platform">Partner platform</option><option value="synthetic_demo">Synthetic demo</option></select></label>
          </div>
          <div className="profile-sheet__footer"><p><Info size={14} aria-hidden="true" /> Keep the profile source accurate. Assura does not infer a rider's work pattern.</p><Button variant="outline" type="submit" disabled={profileSaving}>{profileSaving ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <Check size={16} aria-hidden="true" />}{profileSaving ? "Saving…" : "Save profile"}</Button></div>
          <div className="profile-generate"><div><span className="eyebrow">READY TO COMPARE?</span><p>Generate a new ranked list from this profile.</p></div><Button variant="red" onClick={onRecommend} disabled={recommendationsBusy}>{recommendationsBusy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <ArrowRight size={16} aria-hidden="true" />}{recommendationsBusy ? "Comparing…" : "Compare options"}</Button></div>
        </form>

        <section className="recommendation-results">
          <div className="section-label-row"><div><p className="eyebrow">PRODUCT CATALOGUE / ACTIVE OPTIONS</p><h2 className="serif-heading">Ranked for your profile</h2></div><span className="mono">SCORE / 100</span></div>
          {!run ? (
            <div className="results-empty"><Sparkles size={24} strokeWidth={1.5} aria-hidden="true" /><h3>Your comparison will appear here.</h3><p>Save a profile, then ask Assura to rank available catalogue options. A behaviour profile is required by the API.</p></div>
          ) : (
            <>
              <div className="run-meta"><span>RUN <b>{run.run_id.slice(0, 8).toUpperCase()}</b></span><span>INPUT <b>{run.inputs_source.replaceAll("_", " ")}</b></span><time>{formatDate(run.generated_at)}</time></div>
              {run.items.map((item) => (
                <article className="product-slip" key={item.product_id}>
                  <div className="product-slip__rank">{String(item.rank).padStart(2, "0")}</div>
                  <div className="product-slip__content"><div className="product-slip__meta"><span className="eyebrow">{item.coverage_type.replaceAll("_", " ")}</span><span className="mono">{item.product_code}</span></div><h3>{item.product_name}</h3><p className="product-slip__insurer">{item.insurer_name}</p><p className="product-slip__description">{item.description}</p><p className="product-slip__rationale">{item.rationale}</p>
                    <div className="product-specs"><span><small>MONTHLY</small><b>{formatMoney(item.monthly_premium_inr)}</b></span><span><small>LIMIT</small><b>{formatMoney(item.coverage_limit_inr)}</b></span><span><small>WAITING</small><b>{item.waiting_period_days} days</b></span></div>
                    {item.coverage_gaps_addressed.length > 0 && <p className="gap-note"><Info size={14} aria-hidden="true" /> {item.coverage_gaps_addressed.join(" · ")}</p>}
                    <details className="product-terms"><summary>Eligibility and exclusions</summary><div><h4>Eligibility conditions</h4>{item.eligible_conditions.length ? <ul>{item.eligible_conditions.map((condition, index) => <li key={index}>{condition}</li>)}</ul> : <p>Not stated in this result.</p>}<h4>Exclusions</h4>{item.exclusions.length ? <ul>{item.exclusions.map((exclusion, index) => <li key={index}>{exclusion}</li>)}</ul> : <p>Not stated in this result.</p>}</div></details>
                    <div className="claim-rate-note"><span className="mono">CLAIM-RATE EVIDENCE / {item.claim_rate_evidence.basis.replaceAll("_", " ")}</span>{item.claim_rate_evidence.claim_rate_pct != null && <b className="claim-rate-note__value">{item.claim_rate_evidence.claim_rate_pct}% · NOT A GUARANTEE</b>}<p>{item.claim_rate_evidence.note}</p></div>
                  </div>
                  <div className="product-slip__score"><strong>{Math.round(item.suitability_score)}</strong><span>SUITABILITY</span></div>
                </article>
              ))}
              <div className="caveat-list"><p className="eyebrow">READ BEFORE COMPARING</p>{run.caveats.map((caveat, index) => <p key={index}><Info size={14} aria-hidden="true" />{caveat}</p>)}</div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}

function PercentField({ label, value, onChange }: { label: string; value: number; onChange: (value: string) => void }) {
  return <label className="field"><span>{label}<small>PERCENT</small></span><div className="input-suffix"><input type="number" min="0" max="100" step="1" value={value} onChange={(event) => onChange(event.target.value)} required /><b>%</b></div></label>;
}

function UploadDialog({
  busy,
  onClose,
  onUpload,
}: {
  busy: boolean;
  onClose: () => void;
  onUpload: (file: File, documentName: string) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [fileError, setFileError] = useState("");
  const fileRef = useRef<HTMLInputElement | null>(null);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!file) {
      setFileError("Choose a PDF, DOCX, JPG or PNG policy document.");
      return;
    }
    onUpload(file, name.trim() || file.name);
  };

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget && !busy) onClose();
    }}>
      <section className="modal-card" role="dialog" aria-modal="true" aria-labelledby="upload-title">
        <div className="modal-card__top"><span className="eyebrow">POLICY INTAKE / NEW FILE</span><button className="icon-button" onClick={onClose} disabled={busy} aria-label="Close upload dialog"><X size={20} aria-hidden="true" /></button></div>
        <h2 id="upload-title" className="serif-heading">Add a policy document.</h2>
        <p className="modal-copy">Choose your policy PDF, DOCX, JPG or PNG. Assura stores it privately and adds page references to extracted terms.</p>
        <form onSubmit={submit}>
          <label className="field field--modal"><span>File label <small>OPTIONAL</small></span><input value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Accident cover policy" /></label>
          <input ref={fileRef} type="file" className="visually-hidden" aria-label="Choose a policy document file" accept=".pdf,.docx,.jpg,.jpeg,.png,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,image/jpeg,image/png" onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            setFileError("");
          }} />
          <button className={cn("dropzone", file && "dropzone--selected")} type="button" onClick={() => fileRef.current?.click()}>
            {file ? <FileCheck2 size={27} aria-hidden="true" /> : <Upload size={27} aria-hidden="true" />}
            <b>{file ? file.name : "Choose a file from this device"}</b>
            <span>{file ? `${(file.size / 1024 / 1024).toFixed(2)} MB · ${file.type || "File type will be checked"}` : "PDF, DOCX, JPG or PNG · up to configured upload limit"}</span>
            <span className="dropzone__action">{file ? "Choose another file" : "Browse files"}</span>
          </button>
          {fileError && <p className="field-error" role="alert">{fileError}</p>}
          <div className="upload-privacy"><Info size={15} aria-hidden="true" /><span>Only upload a document you have permission to share. Assura does not provide legal or insurance advice.</span></div>
          <div className="modal-actions"><Button variant="quiet" onClick={onClose} disabled={busy}>Cancel</Button><Button variant="red" type="submit" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <Upload size={16} aria-hidden="true" />}{busy ? "Uploading…" : "Upload document"}</Button></div>
        </form>
      </section>
    </div>
  );
}

function StatusDialog({
  status,
  onClose,
  onRetry,
  onOpenPolicy,
}: {
  status: DocumentStatus;
  onClose: () => void;
  onRetry: () => void;
  onOpenPolicy: (id: string) => void;
}) {
  const processing = ["uploaded", "extracting", "extracted"].includes(status.status);
  const [retrying, setRetrying] = useState(false);
  const retry = async () => {
    setRetrying(true);
    await onRetry();
    setRetrying(false);
  };
  return (
    <div className="modal-backdrop" role="presentation">
      <section className="modal-card status-card" role="dialog" aria-modal="true" aria-labelledby="status-title">
        <div className="modal-card__top"><span className="eyebrow">DOCUMENT PROCESSING / LIVE STATUS</span><button className="icon-button" onClick={onClose} aria-label="Close document status"><X size={20} aria-hidden="true" /></button></div>
        <div className={cn("status-icon", `status-icon--${status.status}`)}>{processing ? <LoaderCircle className="spin" size={27} aria-hidden="true" /> : status.status === "classified" ? <Check size={27} aria-hidden="true" /> : <CircleAlert size={27} aria-hidden="true" />}</div>
        <h2 id="status-title" className="serif-heading">{status.status === "classified" ? "Your document is ready." : status.status === "failed" ? "We couldn't finish this file." : "Your file is being read."}</h2>
        <p className="status-description">{status.document_name} · {status.original_filename}</p>
        <div className="processing-steps">
          {["uploaded", "extracting", "extracted", "classified"].map((step, index) => {
            const order = ["uploaded", "extracting", "extracted", "classified"].indexOf(status.status);
            const complete = status.status === "failed" ? index < order : index <= order;
            return <div key={step} className={cn("processing-step", complete && "is-complete", status.status === step && "is-current")}><span>{complete ? <Check size={13} aria-hidden="true" /> : index + 1}</span><b>{step === "extracted" ? "Pages extracted" : step[0].toUpperCase() + step.slice(1)}</b></div>;
          })}
        </div>
        {status.processing_error && <div className="status-error"><CircleAlert size={16} aria-hidden="true" /><span>{status.processing_error}</span></div>}
        <div className="status-meta"><span>PAGE COUNT <b>{status.page_count || "—"}</b></span><span>ATTEMPTS <b>{status.processing_attempts}</b></span><span>METHODS <b>{status.extraction_methods.join(", ") || "Pending"}</b></span></div>
        <p className="status-poll">{processing ? "This window updates automatically while processing continues." : status.status === "failed" ? "You can retry after checking the file or provider setup." : "Source pages and extracted clauses are now available in the policy record."}</p>
        <div className="modal-actions">
          {status.status === "failed" && <Button variant="outline" onClick={() => void retry()} disabled={retrying}>{retrying ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <RefreshCw size={16} aria-hidden="true" />}{retrying ? "Queueing…" : "Retry processing"}</Button>}
          {status.policy_id && status.status === "classified" && <Button variant="red" onClick={() => onOpenPolicy(status.policy_id!)}>Open policy detail <ArrowRight size={16} aria-hidden="true" /></Button>}
          <Button variant={status.status === "classified" ? "quiet" : "ink"} onClick={onClose}>{processing ? "Continue in background" : "Done"}</Button>
        </div>
      </section>
    </div>
  );
}

export default App;
