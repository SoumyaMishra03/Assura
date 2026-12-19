import {
  ArrowLeft,
  ArrowRight,
  AudioLines,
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
  Upload,
  Volume2,
  X,
} from "lucide-react";
import {
  type FormEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { api, apiOrigin, ApiError, RIDER_ID } from "./api";
import { DEMO_BEHAVIOR, DEMO_DETAIL, DEMO_POLICIES } from "./demo";
import scooterRider from "../../img/drawing-man-riding-scooter-with-box-front_349618-44625.avif";
import type {
  BehaviorProfile,
  DocumentStatus,
  PolicyDetail,
  PolicyListItem,
  RecommendationRun,
} from "./types";

type View = "desk" | "policies" | "recommendations" | "claim" | "evidence" | "report";
type Connection = "checking" | "connected" | "offline";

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

const INCIDENT_TYPES = [
  "Accident",
  "Hospitalization",
  "Bandh",
  "Severe weather",
  "Breakdown",
  "Other",
];
const EVIDENCE_TYPES = [
  "Photo",
  "Medical bill",
  "FIR",
  "Platform shift log",
  "Weather record",
  "Repair receipt",
  "Other",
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

function ErrorNotice({ error, onDismiss }: { error: string; onDismiss?: () => void }) {
  return (
    <div className="notice notice--error" role="alert">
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
  const [caseTranscript, setCaseTranscript] = useState("");
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [voiceLanguage, setVoiceLanguage] = useState("en-IN");
  const [profileSaving, setProfileSaving] = useState(false);
  const [recommendationsBusy, setRecommendationsBusy] = useState(false);
  const [audioBusy, setAudioBusy] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const loadPolicies = useCallback(async () => {
    try {
      const result = await api.listPolicies();
      setPolicies(result.items);
      setPolicyTotal(result.total);
      setUsingDemoPolicies(false);
      setConnection("connected");
      setError("");
      return result.items;
    } catch (reason) {
      setConnection("offline");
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
      api.live().then(() => setConnection("connected")).catch(() => setConnection("offline")),
      loadPolicies(),
      loadBehavior(),
    ]);
  }, [loadBehavior, loadPolicies]);

  useEffect(() => {
    if (!toast) return;
    const handle = window.setTimeout(() => setToast(""), 3800);
    return () => window.clearTimeout(handle);
  }, [toast]);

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

  const speak = async (text: string) => {
    setAudioBusy(true);
    setError("");
    try {
      const url = await api.synthesize(text, "en-IN");
      if (audioRef.current) {
        audioRef.current.src = url;
        await audioRef.current.play();
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Audio could not be created.");
    } finally {
      setAudioBusy(false);
    }
  };

  const transcribe = async (file: File) => {
    setVoiceBusy(true);
    setError("");
    try {
      const transcript = await api.transcribe(file, voiceLanguage);
      setCaseTranscript(transcript.text);
      setToast(`Voice note transcribed in ${transcript.language_code}. It has not been saved as a claim.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Voice transcription failed.");
    } finally {
      setVoiceBusy(false);
    }
  };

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
    setError("");
    if (next === "recommendations") void loadBehavior();
  };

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

        <div className="sidebar__rule"><span>CLAIMGUARD · UI PREVIEW</span><span className="rule-line" /></div>
        <nav className="nav-list" aria-label="ClaimGuard preview screens">
          {CLAIM_NAV.map(({ id, label, icon: Icon }) => (
            <button key={id} className={cn("nav-item nav-item--preview", view === id && "is-active")} onClick={() => navigate(id)}>
              <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
              <span>{label}</span>
              <span className="nav-status">PREVIEW</span>
            </button>
          ))}
        </nav>

        <div className="sidebar__bottom">
          <div className="pilot-mark"><span className="pilot-mark__dot" /> COMPONENT 1 · POLICY DESK</div>
          <p>Component 2 claim routes exist on the backend branch; these frontend screens do not call them yet.</p>
        </div>
      </aside>

      <div className="workspace">
        <header className="topbar">
          <div className="breadcrumb"><span>ASSURA</span><ChevronRight size={13} aria-hidden="true" /><strong>{viewLabel(view)}</strong></div>
          <div className="topbar__actions">
            <span className={cn("connection-pill", connection === "connected" ? "connection-pill--up" : "connection-pill--down")}>
              <i />{connection === "connected" ? "API connected" : connection === "checking" ? "Checking API" : "Preview mode"}
            </span>
            <span className="topbar__rider"><span className="avatar avatar--small">R</span><span>Rider · {RIDER_ID.slice(0, 8)}</span></span>
          </div>
        </header>

        <main id="main-content" className="main-content">
          {connection === "offline" && (
            <div className="mode-banner" role="status">
              <Info size={15} aria-hidden="true" />
              <span><b>Preview mode.</b> Showing clearly labelled sample records; connect the API to load or save your own policy data.</span>
              <span className="mono">{apiOrigin()}</span>
            </div>
          )}
          {error && <ErrorNotice error={error} onDismiss={() => setError("")} />}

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
              onSaveBehavior={saveBehavior}
              onRecommend={makeRecommendations}
              profileSaving={profileSaving}
              recommendationsBusy={recommendationsBusy}
            />
          )}
          {view === "claim" && (
            <ClaimDesk
              onNavigate={navigate}
              transcript={caseTranscript}
              onTranscribe={transcribe}
              busy={voiceBusy}
              language={voiceLanguage}
              onLanguage={setVoiceLanguage}
              onClearTranscript={() => setCaseTranscript("")}
            />
          )}
          {view === "evidence" && <EvidenceRegister />}
          {view === "report" && <AssessmentReport />}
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
    claim: "ClaimGuard · preview",
    evidence: "Evidence · preview",
    report: "Reports · preview",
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
          <p>Claim intake and readiness routes exist on the backend branch. This screen is a preview and does not call those APIs.</p>
          <Button variant="ink" onClick={() => onNavigate("claim")}>View claim flow <ArrowRight size={16} aria-hidden="true" /></Button>
          <StatusStamp tone="yellow">PLANNED · NOT CONNECTED</StatusStamp>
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
          <div className="section-label-row"><div><p className="eyebrow">COMPONENT 2 / CLAIM PREPARATION</p><h2 className="serif-heading">ClaimGuard flow</h2></div><StatusStamp tone="yellow">PLANNED</StatusStamp></div>
          <ol className="claim-overview__steps">
            <li><b>01</b><span>Describe an incident by text or voice</span></li>
            <li><b>02</b><span>Collect evidence and show what is missing</span></li>
            <li><b>03</b><span>Compare rider-owned policies and cite terms</span></li>
            <li><b>04</b><span>Review a versioned readiness report</span></li>
            <li><b>05</b><span>Log a claim package locally in Assura</span></li>
          </ol>
          <p className="claim-overview__notice"><Info size={15} aria-hidden="true" /> Planned flow only. No claim data is created or sent to an insurer.</p>
          <Button variant="outline" onClick={() => onNavigate("claim")}>View documented flow <ArrowRight size={16} aria-hidden="true" /></Button>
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
  onSpeak: (text: string) => void;
  audioBusy: boolean;
  usingDemo: boolean;
}) {
  const [activeGroup, setActiveGroup] = useState("all");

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
            <div className="summary-sheet__heading"><p className="eyebrow">PLAIN-LANGUAGE SUMMARY / GENERATED FROM PROVIDED CLAUSES</p><button className="sound-button" disabled={audioBusy} onClick={() => onSpeak(selectedPolicy.summary!.summary_text)}><Volume2 size={16} aria-hidden="true" />{audioBusy ? "Preparing…" : "Listen"}</button></div>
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
          <div className="section-label-row"><div><p className="eyebrow">DOCUMENT REGISTER / PAGE CITATIONS</p><h2 className="serif-heading">Original words, clearly cited</h2></div></div>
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
                    <div className="explanation-note"><span>IN PLAIN WORDS</span><p>{clause.simplified_explanation}</p></div>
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

function Recommendations({
  behavior,
  behaviorIsDemo,
  run,
  onBehaviorChange,
  onSaveBehavior,
  onRecommend,
  profileSaving,
  recommendationsBusy,
}: {
  behavior: BehaviorProfile;
  behaviorIsDemo: boolean;
  run: RecommendationRun | null;
  onBehaviorChange: (field: keyof BehaviorProfile, value: string) => void;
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

function PreviewNotice() {
  return (
    <div className="preview-notice">
      <span className="preview-notice__seal"><Info size={18} aria-hidden="true" /></span>
      <div><b>Backend API available · frontend not integrated</b><p>Claim intake, evidence, assessment, readiness and local-log routes are implemented on the backend branch, but this frontend does not call them. This screen is descriptive and does not create or change claim records.</p></div>
      <StatusStamp tone="yellow">UI PREVIEW</StatusStamp>
    </div>
  );
}

function ClaimDesk({
  onNavigate,
  transcript,
  onTranscribe,
  busy,
  language,
  onLanguage,
  onClearTranscript,
}: {
  onNavigate: (view: View) => void;
  transcript: string;
  onTranscribe: (file: File) => void;
  busy: boolean;
  language: string;
  onLanguage: (language: string) => void;
  onClearTranscript: () => void;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  return (
    <div className="page page--claim">
      <SectionHeading eyebrow="COMPONENT 2 / CLAIMS INTAKE & READINESS" title="ClaimGuard" description="The backend includes claim preparation routes. This frontend shows the documented flow but does not yet integrate with those endpoints." />
      <PreviewNotice />
      <div className="claim-plan">
        <aside className="claim-plan__rail">
          <span className="eyebrow">CLAIMGUARD / FLOW</span>
          <h2>From incident<br />to a prepared<br />local file.</h2>
          <p>Planned claim states: draft, intake, evidence-needed, ready-for-review, logged, and closed.</p>
          <ol className="claim-plan__steps">
            <li><b>01</b><span>Incident intake</span></li>
            <li><b>02</b><span>Evidence checklist</span></li>
            <li><b>03</b><span>Policy comparison</span></li>
            <li><b>04</b><span>Readiness report</span></li>
            <li><b>05</b><span>Local claim log</span></li>
          </ol>
        </aside>
        <div className="claim-plan__content">
          <section className="claim-plan__section">
            <p className="eyebrow">01 / INCIDENT INTAKE · PLANNED</p>
            <h3>Tell Assura what happened.</h3>
            <p>The documented flow accepts text or a voice transcript, extracts structured details, asks follow-up questions for missing information, and lets the rider correct those details before assessment.</p>
            <div className="incident-type-list" aria-label="Documented incident types">
              {INCIDENT_TYPES.map((type) => <span key={type}>{type}</span>)}
            </div>
            <div className="claim-fields">
              {[
                "Date and time",
                "Location",
                "What happened",
                "Injury or damage",
                "People involved",
                "Work / shift context",
                "Estimated earnings impact",
                "Evidence already available",
              ].map((field) => <div key={field}><span>{field}</span><StatusStamp tone="ink">INTAKE FIELD</StatusStamp></div>)}
            </div>
            <div className="case-voice">
              <div className="case-voice__copy"><p className="eyebrow">SHARED VOICE SERVICE / AVAILABLE</p><h3>Transcribe a voice note</h3><p>This calls the shared speech-to-text route. It does not create a claim or parse the transcript into an incident profile.</p></div>
              <div className="case-voice__controls">
                <label className="voice-language">Voice note language<select value={language} onChange={(event) => onLanguage(event.target.value)}><option value="en-IN">English (India)</option><option value="hi-IN">Hindi</option><option value="kn-IN">Kannada</option><option value="ta-IN">Tamil</option><option value="te-IN">Telugu</option></select></label>
                <input ref={inputRef} className="visually-hidden" type="file" aria-label="Choose a voice note audio file" accept="audio/*,.wav,.mp3,.m4a,.webm" onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) onTranscribe(file);
                  event.currentTarget.value = "";
                }} />
                <Button variant="red" onClick={() => inputRef.current?.click()} disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <Mic size={16} aria-hidden="true" />}{busy ? "Transcribing…" : "Choose a voice note"}</Button>
              </div>
              {transcript && <div className="transcript-slip"><div><AudioLines size={17} aria-hidden="true" /><span className="eyebrow">TRANSCRIPT / NOT SAVED</span></div><p>{transcript}</p><button className="text-button" onClick={onClearTranscript}>Clear transcript</button></div>}
            </div>
          </section>
          <section className="claim-plan__section">
            <p className="eyebrow">02–05 / EVIDENCE, MATCHING, REPORT, LOCAL LOG</p>
            <h3>Prepare, then log in Assura.</h3>
            <p>The planned service checks rider-owned policies against the reported incident, records supporting and weakening factors with policy citations, lists missing evidence and next actions, and preserves report versions when the rider adds evidence or corrects details.</p>
            <div className="claim-plan__boundary"><ShieldAlert size={17} aria-hidden="true" /><span>A logged claim is an Assura record only. No insurer, broker or payment submission is part of this prototype.</span></div>
          </section>
          <nav className="claim-plan__related" aria-label="Related planned ClaimGuard screens">
            <p className="eyebrow">RELATED PLANNED SCREENS</p>
            <Button variant="outline" onClick={() => onNavigate("evidence")}>Evidence checklist <ArrowRight size={16} aria-hidden="true" /></Button>
            <Button variant="outline" onClick={() => onNavigate("report")}>Readiness report outline <ArrowRight size={16} aria-hidden="true" /></Button>
          </nav>
        </div>
      </div>
    </div>
  );
}

function EvidenceRegister() {
  return (
    <div className="page page--evidence">
      <SectionHeading eyebrow="COMPONENT 2 / EVIDENCE INTAKE" title="Evidence register" description="The planned checklist is driven by incident type and policy requirements. No evidence is uploaded or stored in this preview." />
      <PreviewNotice />
      <div className="evidence-plan">
        <section className="evidence-plan__types">
          <p className="eyebrow">DOCUMENTED EVIDENCE TYPES</p>
          <h2 className="serif-heading">A checklist, not a blanket rule.</h2>
          <p>Examples listed in the project plan. Which items apply should depend on the incident and the rider's policy.</p>
          <ul>{EVIDENCE_TYPES.map((type) => <li key={type}><FileText size={17} aria-hidden="true" />{type}</li>)}</ul>
        </section>
        <section className="evidence-plan__states">
          <p className="eyebrow">PLANNED STATUS DISTINCTIONS</p>
          <div><StatusStamp tone="red">MISSING</StatusStamp><p>Required information or evidence is not present.</p></div>
          <div><StatusStamp tone="yellow">NOT PROVIDED</StatusStamp><p>No item has been supplied yet; this is not a verification result.</p></div>
          <div><StatusStamp tone="ink">NOT REQUIRED / UNKNOWN</StatusStamp><p>The checklist does not establish whether an item is required.</p></div>
          <div className="evidence-plan__warning"><Info size={17} aria-hidden="true" /><p>An uploaded file would retain its timestamp, source filename, description and verification state. Uploading would not mean it is verified.</p></div>
        </section>
      </div>
    </div>
  );
}

function AssessmentReport() {
  return (
    <div className="page page--report">
      <SectionHeading eyebrow="COMPONENT 2 / POLICY MATCHING & READINESS" title="Readiness report" description="The documented assessment compares a rider's incident against their uploaded policies and keeps its supporting sources visible." />
      <PreviewNotice />
      <article className="report-plan">
        <header><span className="eyebrow">PLANNED REPORT / CONTENTS</span><h2 className="serif-heading">Evidence-backed, versioned, and clear about uncertainty.</h2></header>
        <div className="report-plan__grid">
          <section><span>01</span><h3>Policy match</h3><p>Shortlisted rider-owned policies, checked against policy period and the reported incident.</p></section>
          <section><span>02</span><h3>Terms and sources</h3><p>Relevant coverage, exclusions, eligibility, waiting periods, limits, conditions and required evidence with clause/page citations.</p></section>
          <section><span>03</span><h3>Assessment factors</h3><p>Supporting and weakening factors, fit rationale, and potential rejection risks; no binding coverage decision.</p></section>
          <section><span>04</span><h3>Missing evidence</h3><p>Evidence gaps and recommended next actions, distinguishing unknown or unprovided items from confirmed requirements.</p></section>
          <section><span>05</span><h3>Report versions</h3><p>New evidence or corrected incident details would produce a new report version while preserving earlier versions.</p></section>
          <section><span>06</span><h3>Local claim log</h3><p>After required intake is complete, the package can be logged in Assura. It is not sent to an insurer.</p></section>
        </div>
        <footer><Info size={17} aria-hidden="true" /><p>No readiness assessment or score is generated here. Any future percentage would be labelled illustrative, not actuarially validated, and not an insurer decision or guarantee.</p></footer>
      </article>
    </div>
  );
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

\n
